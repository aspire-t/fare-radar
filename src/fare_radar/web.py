from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote

import uvicorn
import yaml
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse

from .filter import star_level
from .models import TZ
from .quality import aggregate_profiles
from .routes import DEST_KEYWORDS, ORIGIN_KEYWORDS, parse_route
from .travel_date import parse_travel_date
from .web_data import filter_notes, published_at_from_note_id, sort_notes

app = FastAPI(title="fare-radar dashboard")

_rows_cache: dict[str, tuple[tuple, list[dict]]] = {}


def _load_rows() -> list[dict]:
    """按 DB 文件指纹缓存基础行，避免每次请求重做时间解析。

    前提：SQLite 使用 delete/truncate journal（当前配置）。若改为 WAL，
    主库 mtime 可能不变，需把 -wal 文件指纹一并纳入 key。
    """
    path = Path(app.state.db_path)
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _rows_cache.get(str(path))
    if cached and cached[0] == key:
        return [dict(row) for row in cached[1]]
    with sqlite3.connect(path) as conn:
        has_context = "context" in {
            row[1] for row in conn.execute("PRAGMA table_info(notes)").fetchall()
        }
        select = (
            "SELECT note_id, blogger_user_id, title, xsec_token, context FROM notes"
            if has_context
            else "SELECT note_id, blogger_user_id, title, xsec_token, '' FROM notes"
        )
        raw = conn.execute(select).fetchall()
    rows = [
        {
            "note_id": nid,
            "blogger_user_id": uid,
            "title": title,
            "context": context,
            "published_at": published_at_from_note_id(nid),
        }
        for nid, uid, title, _token, context in raw
    ]
    _rows_cache[str(path)] = (key, [dict(row) for row in rows])
    return [dict(row) for row in rows]


def configure(db_path: Path, config_path: Path) -> None:
    app.state.db_path = Path(db_path)
    app.state.config_path = Path(config_path)
    with app.state.config_path.open(encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
    app.state.names = {
        str(item.get("user_id", "")).strip(): str(item.get("name") or item.get("handle") or "").strip()
        for item in (raw.get("bloggers") or [])
        if item.get("user_id") and (item.get("name") or item.get("handle"))
    }


def _ready() -> bool:
    return hasattr(app.state, "db_path")


def _name_of(user_id: str) -> str:
    return app.state.names.get(user_id, user_id[:8])


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"invalid date: {value}")


@app.get("/api/bloggers")
def api_bloggers():
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    with sqlite3.connect(app.state.db_path) as conn:
        rows = conn.execute(
            "SELECT blogger_user_id, COUNT(*) FROM notes GROUP BY blogger_user_id"
        ).fetchall()
    return [
        {"user_id": uid, "name": _name_of(uid), "note_count": count}
        for uid, count in sorted(rows, key=lambda r: -r[1])
    ]


def _load_quality_rows() -> dict[str, dict]:
    """读取全部单帖质量分；旧库没有 post_quality 表时返回空。"""
    with sqlite3.connect(app.state.db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='post_quality'"
        ).fetchone()
        if not exists:
            return {}
        rows = conn.execute(
            "SELECT note_id, completeness, credibility, usefulness, clarity, "
            "overall, on_topic, reason, evidence FROM post_quality"
        ).fetchall()
    return {
        row[0]: {
            "completeness": row[1],
            "credibility": row[2],
            "usefulness": row[3],
            "clarity": row[4],
            "overall": row[5],
            "on_topic": bool(row[6]),
            "reason": row[7],
            "evidence": row[8],
        }
        for row in rows
    }


def _latest_ad_verdicts() -> dict[str, str]:
    with sqlite3.connect(app.state.db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='llm_calls'"
        ).fetchone()
        if not exists:
            return {}
        rows = conn.execute(
            "SELECT note_id, verdict FROM llm_calls "
            "WHERE verdict IN ('YES', 'NO') ORDER BY id DESC"
        ).fetchall()
    verdicts: dict[str, str] = {}
    for nid, verdict in rows:
        verdicts.setdefault(nid, verdict)
    return verdicts


@app.get("/api/blogger-profiles")
def api_blogger_profiles():
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    scores = _load_quality_rows()
    ad_verdicts = _latest_ad_verdicts()
    ad_note_ids = {nid for nid, verdict in ad_verdicts.items() if verdict == "YES"}
    notes = []
    for row in _load_rows():
        notes.append(
            {
                "note_id": row["note_id"],
                "blogger_user_id": row["blogger_user_id"],
                "published_at": row["published_at"],
                "star_level": star_level(row["title"], row["context"]),
            }
        )
    names = dict(getattr(app.state, "names", {}))
    return aggregate_profiles(
        notes, scores, ad_note_ids, names, datetime.now(TZ)
    )


@app.get("/api/travel-dates")
def api_travel_dates():
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    with sqlite3.connect(app.state.db_path) as conn:
        rows = conn.execute(
            "SELECT note_id, title FROM notes"
        ).fetchall()
    counts: dict[str, tuple[str, int]] = {}
    for nid, title in rows:
        td = parse_travel_date(title, published_at_from_note_id(nid))
        if td is None:
            continue
        label, count = counts.get(td.value, (td.label, 0))
        counts[td.value] = (label, count + 1)
    return [
        {"value": value, "label": label, "count": count}
        for value, (label, count) in sorted(counts.items(), key=lambda kv: -kv[1][1])
    ]


@app.get("/api/llm-calls")
def api_llm_calls(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    with sqlite3.connect(app.state.db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='llm_calls'"
        ).fetchone()
        if not exists:
            return {"total": 0, "calls": []}
        total = conn.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0]
        rows = conn.execute(
            "SELECT note_id, title, verdict, created_at FROM llm_calls "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
    return {
        "total": total,
        "calls": [
            {"note_id": nid, "title": title, "verdict": verdict, "created_at": created}
            for nid, title, verdict, created in rows
        ],
    }


@app.get("/api/routes")
def api_routes():
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    with sqlite3.connect(app.state.db_path) as conn:
        titles = [row[0] for row in conn.execute("SELECT title FROM notes").fetchall()]
    origin_counts: dict[str, int] = {}
    dest_counts: dict[str, int] = {}
    for title in titles:
        origins, dests = parse_route(title)
        for word in set(origins):
            origin_counts[word] = origin_counts.get(word, 0) + 1
        for word in set(dests):
            dest_counts[word] = dest_counts.get(word, 0) + 1
    def build(counts: dict[str, int], order: tuple[str, ...]):
        return [
            {"word": word, "count": counts[word]}
            for word in sorted((w for w in order if counts.get(w)), key=lambda w: -counts[w])
        ]
    return {
        "origins": build(origin_counts, ORIGIN_KEYWORDS),
        "dests": build(dest_counts, DEST_KEYWORDS),
    }


@app.get("/api/notes")
def api_notes(
    blogger_id: str = "",
    start: str = "",
    end: str = "",
    origin: str = "",
    dest: str = "",
    q: str = "",
    travel: str = "",
    star: str = "",
    sort: str = "",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    start_date = _parse_date(start)
    end_date = _parse_date(end)
    rows = _load_rows()
    rows = filter_notes(rows, blogger_id or None, start_date, end_date)
    if origin or dest:
        filtered = []
        for row in rows:
            origins, dests = parse_route(row["title"])
            if origin and origin not in origins:
                continue
            if dest and dest not in dests:
                continue
            filtered.append(row)
        rows = filtered
    if q:
        needle = q.lower()
        rows = [row for row in rows if needle in row["title"].lower()]
    for row in rows:
        row["_travel"] = parse_travel_date(row["title"], row["published_at"])
        row["_star"] = star_level(row["title"], row["context"])
    if travel:
        rows = [row for row in rows if row["_travel"] and row["_travel"].value == travel]
    if star:
        try:
            threshold = int(star)
        except ValueError:
            threshold = None
        if threshold is not None:
            rows = [row for row in rows if row["_star"] >= threshold]
    if sort in ("smart", "star"):
        now = datetime.now(TZ)

        def sort_score(r):
            pub = r["published_at"]
            age_days = (now - pub).total_seconds() / 86400 if pub else 999
            freshness = max(0.0, 12.0 - age_days * 0.8)
            return r["_star"] * 2 + freshness

        rows.sort(
            key=lambda r: (
                sort_score(r),
                r["published_at"] or datetime.min.replace(tzinfo=TZ),
            ),
            reverse=True,
        )
    else:
        rows = sort_notes(rows)
    page = rows[offset : offset + limit]
    page_ids = [row["note_id"] for row in page]
    ad_verdicts: dict[str, str] = {}
    if page_ids:
        with sqlite3.connect(app.state.db_path) as conn:
            has_calls = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='llm_calls'"
            ).fetchone()
            if has_calls:
                placeholders = ",".join("?" * len(page_ids))
                found = conn.execute(
                    f"SELECT note_id, verdict FROM llm_calls "
                    f"WHERE note_id IN ({placeholders}) AND verdict LIKE 'YES%' "
                    f"ORDER BY id DESC",
                    page_ids,
                ).fetchall()
                for nid, verdict in found:
                    ad_verdicts.setdefault(nid, verdict)
    quality_scores = _load_quality_rows()
    notes = [
        {
            "note_id": row["note_id"],
            "title": row["title"],
            "blogger_name": _name_of(row["blogger_user_id"]),
            "published_at": row["published_at"].isoformat() if row["published_at"] else None,
            "star_level": row["_star"],
            "travel_label": row["_travel"].label if row["_travel"] else None,
            "ad_verdict": ad_verdicts.get(row["note_id"]),
            "has_context": bool(row.get("context")),
            "quality_score": quality_scores.get(row["note_id"], {}).get("overall"),
            "quality_reason": quality_scores.get(row["note_id"], {}).get("reason", ""),
        }
        for row in page
    ]
    return {"total": len(rows), "notes": notes}


@app.get("/api/note/{note_id}")
def api_note(note_id: str):
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    for row in _load_rows():
        if row["note_id"] == note_id:
            return {
                "note_id": note_id,
                "title": row["title"],
                "context": row.get("context") or "",
                "quality": _load_quality_rows().get(note_id),
            }
    raise HTTPException(status_code=404, detail="note not found")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/go/{note_id}")
def go(note_id: str):
    if not _ready():
        raise HTTPException(status_code=503, detail="not configured")
    with sqlite3.connect(app.state.db_path) as conn:
        row = conn.execute(
            "SELECT xsec_token FROM notes WHERE note_id = ?", (note_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="note not found")
    url = (
        f"https://www.xiaohongshu.com/explore/{note_id}"
        f"?xsec_token={quote(row[0] or '', safe='')}&xsec_source=pc_user"
    )
    return RedirectResponse(url, status_code=302)


@app.get("/")
def index():
    path = Path(__file__).parent / "static" / "index.html"
    if not path.exists():
        raise HTTPException(status_code=503, detail="frontend not installed")
    return FileResponse(path)


if __name__ == "__main__":
    import os
    configure(
        Path(os.getenv("FR_DB_PATH", "/app/data/state.sqlite3")),
        Path(os.getenv("FR_CONFIG_PATH", "/app/config/bloggers.yaml")),
    )
    uvicorn.run(app, host="0.0.0.0", port=8090)
