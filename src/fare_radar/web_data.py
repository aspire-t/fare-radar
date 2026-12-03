from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")
_MIN_DATE = date(2000, 1, 1)


def published_at_from_note_id(note_id: str) -> datetime | None:
    try:
        ts = int(note_id[:8], 16)
        dt = datetime.fromtimestamp(ts, TZ)
    except (ValueError, TypeError, OSError, OverflowError):
        return None
    if dt.date() < _MIN_DATE or dt > datetime.now(TZ) + timedelta(days=1):
        return None
    return dt


def filter_notes(
    rows: list[dict],
    blogger_id: str | None,
    start: date | None,
    end: date | None,
) -> list[dict]:
    out = []
    for row in rows:
        if blogger_id and row.get("blogger_user_id") != blogger_id:
            continue
        published = row.get("published_at")
        if published is None:
            if start is not None or end is not None:
                continue
        else:
            if start is not None and published.date() < start:
                continue
            if end is not None and published.date() > end:
                continue
        out.append(row)
    return out


def sort_notes(rows: list[dict]) -> list[dict]:
    return sorted(
        rows,
        key=lambda r: (r.get("published_at") is not None, r.get("published_at") or datetime.min.replace(tzinfo=TZ)),
        reverse=True,
    )
