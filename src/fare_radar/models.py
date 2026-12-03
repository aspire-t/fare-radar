from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote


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
