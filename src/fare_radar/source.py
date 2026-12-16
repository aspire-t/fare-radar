from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from typing import Any, Protocol

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .config import Blogger

log = logging.getLogger(__name__)
from .models import Note


class LoginExpiredError(RuntimeError):
    pass


class TokenExpiredError(RuntimeError):
    pass


class McpUnavailableError(RuntimeError):
    """MCP 服务不可达（网络/超时等非登录问题）。"""


def _classify_error(message: str) -> RuntimeError | None:
    lowered = message.lower()
    if any(word in lowered for word in ("login", "cookie", "not logged")):
        return LoginExpiredError(message)
    if any(word in lowered for word in ("token", "xsec")):
        return TokenExpiredError(message)
    return None


class ToolCaller(Protocol):
    def call(self, name: str, arguments: dict[str, Any]) -> Any: ...


class NoteSource(Protocol):
    def check_login(self) -> bool: ...

    def list_notes(self, blogger: Blogger) -> list[Note]: ...

    def refresh_token(self, blogger: Blogger) -> str | None: ...

    def get_note_detail(self, note: Note) -> str: ...


class McpNoteSource:
    def __init__(self, caller: ToolCaller):
        self.caller = caller

    def check_login(self) -> bool:
        try:
            result = self.caller.call("check_login_status", {})
        except (LoginExpiredError, TokenExpiredError):
            raise
        except Exception as exc:
            raise McpUnavailableError(str(exc)) from exc
        if isinstance(result, dict):
            for key in ("logged_in", "is_logged_in", "success"):
                if key in result:
                    return bool(result[key])
            text = str(result.get("raw", ""))
            if "已登录" in text and "未登录" not in text:
                return True
            if "未登录" in text:
                return False
            return False
        return bool(result)

    def list_notes(self, blogger: Blogger) -> list[Note]:
        try:
            result = self.caller.call(
                "user_profile",
                {"user_id": blogger.user_id, "xsec_token": blogger.xsec_token},
            )
        except Exception as exc:
            classified = _classify_error(str(exc))
            if classified:
                raise classified from exc
            raise

        if isinstance(result, dict):
            classified = _classify_error(str(result.get("raw", "")))
            if classified:
                raise classified

        if isinstance(result, dict):
            notes_raw = result.get("feeds") or result.get("notes") or []
        else:
            notes_raw = []
        notes: list[Note] = []
        for item in notes_raw:
            card = item.get("noteCard") or {}
            note_id = str(item.get("id") or item.get("note_id") or item.get("feed_id") or "").strip()
            if not note_id:
                continue
            title = (
                item.get("displayTitle")
                or card.get("displayTitle")
                or item.get("display_title")
                or item.get("title")
                or ""
            )
            token = item.get("xsecToken") or item.get("xsec_token") or ""
            notes.append(
                Note(
                    note_id=note_id,
                    blogger_user_id=blogger.user_id,
                    title=str(title),
                    xsec_token=str(token),
                )
            )
        return notes

    def refresh_token(self, blogger: Blogger) -> str | None:
        result = self.caller.call("search_feeds", {"keyword": blogger.handle})
        feeds = result.get("feeds", []) if isinstance(result, dict) else []
        if not feeds:
            return None
        token = feeds[0].get("xsec_token")
        return str(token) if token else None

    def get_note_detail(self, note: Note) -> str:
        result = self.caller.call(
            "get_feed_detail", {"feed_id": note.note_id, "xsec_token": note.xsec_token}
        )
        if not isinstance(result, dict):
            return ""
        note_data = (result.get("data") or {}).get("note") or {}
        return str(note_data.get("desc") or "")


def _tool_result_to_python(result: Any) -> Any:
    if getattr(result, "is_error", False) or getattr(result, "isError", False):
        content = getattr(result, "content", None) or []
        text = "\n".join(getattr(b, "text", "") for b in content if hasattr(b, "text"))
        classified = _classify_error(text)
        if classified:
            raise classified
        raise RuntimeError(f"MCP tool error: {text[:200]}")
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    content = getattr(result, "content", None) or []
    text = "\n".join(getattr(block, "text", "") for block in content if hasattr(block, "text"))
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}


def _streams(value: Any) -> tuple[Any, Any]:
    # mcp 各版本返回 (read, write) 或 (read, write, get_session_id)，只取前两个
    return value[0], value[1]


def make_mcp_caller(endpoint: str) -> ToolCaller:
    """长驻一个事件循环与 MCP session，跨调用复用连接。"""
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def run_loop() -> None:
        asyncio.set_event_loop(loop)
        ready.set()
        loop.run_forever()

    threading.Thread(target=run_loop, daemon=True, name="mcp-loop").start()
    ready.wait()

    session_holder: dict[str, Any] = {}
    session_lock = threading.Lock()
    timeout = float(os.getenv("FR_MCP_TIMEOUT", "15"))

    def close_session() -> None:
        ctx = session_holder.pop("ctx", None)
        session_holder.pop("session", None)
        if ctx is None:
            return

        async def cleanup() -> None:
            session_ctx, streams_ctx = ctx
            try:
                await session_ctx.__aexit__(None, None, None)
            finally:
                await streams_ctx.__aexit__(None, None, None)

        try:
            future = asyncio.run_coroutine_threadsafe(cleanup(), loop)
            future.result(timeout=timeout)
        except Exception as exc:
            log.warning("MCP session cleanup failed: %s", exc)

    def get_session() -> Any:
        with session_lock:
            session = session_holder.get("session")
            if session is not None:
                return session

            async def create() -> Any:
                streams_ctx = streamable_http_client(endpoint)
                streams = await streams_ctx.__aenter__()
                read, write = _streams(streams)
                session_ctx = ClientSession(read, write)
                session = await session_ctx.__aenter__()
                try:
                    await session.initialize()
                except Exception:
                    await session_ctx.__aexit__(None, None, None)
                    await streams_ctx.__aexit__(None, None, None)
                    raise
                session_holder["ctx"] = (session_ctx, streams_ctx)
                return session

            try:
                future = asyncio.run_coroutine_threadsafe(create(), loop)
                session_holder["session"] = future.result(timeout=timeout)
            except Exception:
                close_session()
                raise
            return session_holder["session"]

    class _Caller:
        def call(self, name: str, arguments: dict[str, Any]) -> Any:
            session = get_session()

            async def work() -> Any:
                response = await session.call_tool(name, arguments)
                return _tool_result_to_python(response)

            try:
                future = asyncio.run_coroutine_threadsafe(work(), loop)
                return future.result(timeout=timeout)
            except (LoginExpiredError, TokenExpiredError):
                raise  # 业务信号，连接健康，不重建
            except Exception:
                close_session()  # 网络层失败，关闭旧连接让下次重建
                raise

    return _Caller()
