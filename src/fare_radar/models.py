from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import quote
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


@dataclass(frozen=True)
class Note:
    note_id: str
    blogger_user_id: str
    title: str
    xsec_token: str
    context: str = ""

    @property
    def url(self) -> str:
        return (
            f"https://www.xiaohongshu.com/explore/{self.note_id}"
            f"?xsec_token={quote(self.xsec_token)}&xsec_source=pc_user"
        )
