from __future__ import annotations

import logging

import httpx

from .config import Settings
from .models import Note

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是小红书机票笔记审核员。判断笔记是否在推广某个 App/应用/平台。
广告的定义：明确推荐用户下载、注册、使用某个 App 或网站来订票，或提到某平台名称并引导使用。
以下不算广告：
- 只是提到自己在某平台看到价格（「某程上看到的」）
- 航司官方促销、信用卡活动
- 纯票价分享，没有引导使用某应用
只回答 YES 或 NO。拿不准时回答 NO。"""


def _record(store, note: Note, verdict: str) -> None:
    if store is None:
        return
    try:
        store.record_llm_call(note, verdict)
    except Exception as exc:
        log.warning("record llm call failed for %s: %s", note.note_id, exc)


def is_ad(note: Note, settings: Settings, client=None, store=None) -> bool:
    if store is not None:
        try:
            cached = store.cached_llm_verdict(note.note_id)
        except Exception as exc:
            log.warning("llm cache lookup failed for %s: %s", note.note_id, exc)
        else:
            if cached is not None:
                log.info("ad check %s: %s (cached)", note.note_id, cached)
                return cached == "YES"
    if client is None:
        client = httpx.Client()
    headers = {"Content-Type": "application/json"}
    if settings.llm_api_key:
        headers["Authorization"] = f"Bearer {settings.llm_api_key}"
    body = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"标题：{note.title}\n正文：{note.context}"},
        ],
        "max_tokens": 20,
    }
    try:
        response = client.post(
            settings.llm_endpoint.rstrip("/") + "/chat/completions",
            headers=headers,
            json=body,
            timeout=5.0,
        )
        if response.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {response.status_code}",
                request=httpx.Request("POST", "llm"),
                response=response,
            )
        content = response.json()["choices"][0]["message"]["content"]
        is_ad_result = content.strip().upper() == "YES"
        label = "YES" if is_ad_result else "NO"
        log.info("ad check %s: %s", note.note_id, label)
        _record(store, note, label)
        return is_ad_result
    except Exception as exc:
        if isinstance(exc, httpx.TimeoutException):
            category = "timeout"
        elif isinstance(exc, httpx.HTTPStatusError):
            category = "http"
        elif isinstance(exc, (ValueError, KeyError, TypeError)):
            category = "parse"
        else:
            category = "other"
        log.warning("ad check failed for %s (%s): %s", note.note_id, category, exc)
        _record(store, note, f"ERROR:{category}")
        return False
