from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
import urllib.parse
from itertools import islice
from typing import Callable, Iterable, Iterator

from .filter import star_level
from .models import Note, published_at_from_note_id
from .travel_date import highlighted_label

PostFn = Callable[[str, dict], None]

BATCH_SIZE = 20
CONTEXT_PREVIEW_CHARS = 200


def _context_preview(context: str) -> str:
    """清理正文并截断为一行灰字预览；转义放在截断之后。"""
    clean = re.sub(r"#[^\s#]+#?", "", context or "")
    clean = " ".join(clean.split())
    if len(clean) > CONTEXT_PREVIEW_CHARS:
        clean = clean[:CONTEXT_PREVIEW_CHARS] + "…"
    return clean.replace("<", "&lt;").replace(">", "&gt;")


def chunk_notes(notes: list[Note], size: int = BATCH_SIZE) -> list[list[Note]]:
    return [notes[i : i + size] for i in range(0, len(notes), size)]


def build_cards(notes: list[Note], size: int = BATCH_SIZE) -> Iterator[list[Note]]:
    it = iter(notes)
    while batch := list(islice(it, size)):
        yield batch


def _display_name(note: Note, names: dict[str, str]) -> str:
    return names.get(note.blogger_user_id) or note.blogger_user_id


class WebhookNotifier:
    def __init__(
        self, platform: str, url: str, secret: str | None, post: PostFn,
        highlight_travel: tuple[str, ...] = (),
    ):
        self.platform = platform
        self.url = url
        self.secret = secret
        self.post = post
        self.highlight_travel = highlight_travel

    def _display_title(self, note: Note) -> str:
        level = star_level(note.title, note.context)
        prefix = f"{'⭐' * level} " if level > 1 else ""
        holiday = highlighted_label(
            note.title, published_at_from_note_id(note.note_id), self.highlight_travel
        )
        mark = f"🔥{holiday} " if holiday else ""
        return f"{mark}{prefix}{note.title}"

    def build_payload(self, title: str, lines: list[str]) -> dict:
        heading = title if self.platform == "feishu" else f"**{title}**"
        body = "\n".join([heading, *lines])
        if self.platform == "wecom":
            return {"msgtype": "markdown", "markdown": {"content": body}}
        if self.platform == "dingtalk":
            return {"msgtype": "markdown", "markdown": {"title": title, "text": body}}
        if self.platform == "feishu":
            return {"msg_type": "text", "content": {"text": body}}
        raise ValueError(f"unsupported webhook platform: {self.platform}")

    def build_notes_payload(
        self, title: str, notes: list[Note], names: dict[str, str]
    ) -> dict:
        if self.platform in {"wecom", "dingtalk"}:
            lines = [
                f"**{_display_name(n, names)}**\n[{self._display_title(n)}]({n.url})" for n in notes
            ]
            body = "\n\n".join(lines)
            if self.platform == "wecom":
                return {"msgtype": "markdown", "markdown": {"content": f"**{title}**\n{body}"}}
            return {
                "msgtype": "markdown",
                "markdown": {"title": title, "text": f"### {title}\n{body}"},
            }

        if self.platform == "feishu":
            elements = []
            for index, n in enumerate(notes):
                if index:
                    elements.append({"tag": "hr"})
                lines = [f"**{self._display_title(n)}**"]
                preview = _context_preview(n.context)
                if preview:
                    lines.append(f"<font color='grey'>{preview}</font>")
                lines.append(
                    f"<font color='grey'>{_display_name(n, names)} · "
                    f"[查看笔记]({n.url})</font>"
                )
                elements.append(
                    {
                        "tag": "div",
                        "text": {
                            "tag": "lark_md",
                            "content": "\n".join(lines),
                        },
                    }
                )
            return {
                "msg_type": "interactive",
                "card": {
                    "config": {"wide_screen_mode": True},
                    "header": {
                        "title": {"tag": "plain_text", "content": title},
                        "template": "blue",
                    },
                    "elements": elements,
                },
            }

        raise ValueError(f"unsupported webhook platform: {self.platform}")

    def _signed_url(self) -> str:
        if self.platform != "dingtalk" or not self.secret:
            return self.url
        timestamp = str(int(time.time() * 1000))
        string_to_sign = f"{timestamp}\n{self.secret}"
        digest = hmac.new(
            self.secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256
        ).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(digest).decode("utf-8"))
        separator = "&" if "?" in self.url else "?"
        return f"{self.url}{separator}timestamp={timestamp}&sign={sign}"

    def send(self, title: str, lines: list[str]) -> None:
        self.post(self._signed_url(), self.build_payload(title, lines))

    def send_notes(self, title: str, notes: list[Note], names: dict[str, str]) -> None:
        self.post(self._signed_url(), self.build_notes_payload(title, notes, names))
