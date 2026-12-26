from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Sequence

from .models import Note, published_at_from_note_id


class Store:
    def __init__(self, db_path: Path):
        self.db_path = db_path

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.db_path)

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS bloggers (user_id TEXT PRIMARY KEY)")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS notes ("
                "note_id TEXT PRIMARY KEY, "
                "blogger_user_id TEXT, "
                "title TEXT, "
                "xsec_token TEXT, "
                "first_seen_at TEXT)"
            )
            cols = {row[1] for row in conn.execute("PRAGMA table_info(notes)").fetchall()}
            if "context" not in cols:
                conn.execute("ALTER TABLE notes ADD COLUMN context TEXT NOT NULL DEFAULT ''")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS llm_calls ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "note_id TEXT NOT NULL, "
                "title TEXT NOT NULL, "
                "verdict TEXT NOT NULL, "
                "created_at TEXT NOT NULL)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_llm_calls_created "
                "ON llm_calls(created_at DESC)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS post_quality ("
                "note_id TEXT PRIMARY KEY, "
                "completeness INTEGER NOT NULL, "
                "credibility INTEGER NOT NULL, "
                "usefulness INTEGER NOT NULL, "
                "clarity INTEGER NOT NULL, "
                "overall REAL NOT NULL, "
                "on_topic INTEGER NOT NULL, "
                "reason TEXT NOT NULL DEFAULT '', "
                "evidence TEXT NOT NULL DEFAULT '', "
                "model TEXT NOT NULL DEFAULT '', "
                "created_at TEXT NOT NULL)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notes_blogger "
                "ON notes(blogger_user_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_llm_calls_note "
                "ON llm_calls(note_id, id DESC)"
            )

    def is_known_blogger(self, user_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM bloggers WHERE user_id = ?", (user_id,)
            ).fetchone()
        return row is not None

    def mark_blogger_seen(self, user_id: str, notes: Sequence[Note]) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO bloggers (user_id) VALUES (?)", (user_id,))
            now = datetime.now(timezone.utc).isoformat()
            for note in notes:
                conn.execute(
                    "INSERT OR IGNORE INTO notes "
                    "(note_id, blogger_user_id, title, xsec_token, first_seen_at, context) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (note.note_id, user_id, note.title, note.xsec_token, now, note.context),
                )

    def find_new_notes(self, user_id: str, notes: Sequence[Note]) -> list[Note]:
        if not notes:
            return []
        with self._connect() as conn:
            existing = {
                row[0]
                for row in conn.execute(
                    f"SELECT note_id FROM notes WHERE note_id IN ({','.join('?' * len(notes))})",
                    [note.note_id for note in notes],
                ).fetchall()
            }
        return [note for note in notes if note.note_id not in existing]

    def latest_published_at(self, user_id: str) -> datetime | None:
        with self._connect() as conn:
            ids = [
                row[0]
                for row in conn.execute(
                    "SELECT note_id FROM notes WHERE blogger_user_id = ?", (user_id,)
                ).fetchall()
            ]
        times = [t for t in (published_at_from_note_id(i) for i in ids) if t is not None]
        return max(times) if times else None

    def commit_notes(self, notes: Sequence[Note]) -> None:
        if not notes:
            return
        with self._connect() as conn:
            now = datetime.now(timezone.utc).isoformat()
            for note in notes:
                conn.execute(
                    "INSERT OR IGNORE INTO notes "
                    "(note_id, blogger_user_id, title, xsec_token, first_seen_at, context) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (note.note_id, note.blogger_user_id, note.title, note.xsec_token, now, note.context),
                )

    def unscored_notes(self) -> list[Note]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT n.note_id, n.blogger_user_id, n.title, n.xsec_token, n.context "
                "FROM notes n LEFT JOIN post_quality q ON q.note_id = n.note_id "
                "WHERE q.note_id IS NULL ORDER BY n.note_id DESC"
            ).fetchall()
        return [Note(row[0], row[1], row[2] or "", row[3] or "", row[4] or "") for row in rows]

    def update_note_context(self, note_id: str, context: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE notes SET context = ? WHERE note_id = ?",
                (context, note_id),
            )

    def save_quality(self, note_id: str, result: dict, model: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO post_quality ("
                "note_id, completeness, credibility, usefulness, clarity, overall, "
                "on_topic, reason, evidence, model, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    note_id,
                    int(result["completeness"]),
                    int(result["credibility"]),
                    int(result["usefulness"]),
                    int(result["clarity"]),
                    float(result["overall"]),
                    1 if result.get("on_topic") else 0,
                    str(result.get("reason", "")),
                    str(result.get("evidence", "")),
                    model,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )

    def cached_quality(self, note_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT completeness, credibility, usefulness, clarity, overall, "
                "on_topic, reason, evidence FROM post_quality WHERE note_id = ?",
                (note_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "completeness": row[0],
            "credibility": row[1],
            "usefulness": row[2],
            "clarity": row[3],
            "overall": row[4],
            "on_topic": bool(row[5]),
            "reason": row[6],
            "evidence": row[7],
        }

    def record_llm_call(self, note: Note, verdict: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO llm_calls (note_id, title, verdict, created_at) "
                "VALUES (?, ?, ?, ?)",
                (note.note_id, note.title, verdict, datetime.now(timezone.utc).isoformat()),
            )

    def cached_llm_verdict(self, note_id: str) -> str | None:
        """取最近一次有效判定（YES/NO）；ERROR 视为无缓存，允许重试。"""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT verdict FROM llm_calls WHERE note_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (note_id,),
            ).fetchone()
        if row is None:
            return None
        verdict = row[0]
        return verdict if verdict in {"YES", "NO"} else None

    def prune_llm_calls(self, keep_days: int = 90) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM llm_calls WHERE created_at < ?", (cutoff,))
            return cur.rowcount
