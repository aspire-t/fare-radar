"""Resolve Xiaohongshu handles to (user_id, xsec_token) via a logged-in agent-browser session.

Usage:
    python scripts/resolve_handles.py > /tmp/resolved.json

Requires agent-browser on PATH and a logged-in session (use `--headed` to create one).
"""

import json
import os
import subprocess
import sys
import time

HANDLES = [
    "XIAOYANYA115",
    "4304988717",
    "5281992294",
    "11835067384",
    "26761323784",
    "204200457",
    "26155360018",
    "iCongTou8",
    "6762281876",
    "11520373293",
    "flightsfinder",
    "230707509",
    "T2505100133",
    "A131458888",
    "xiaoyuxing2023",
    "9498328952",
    "423017335",
    "1074372215",
    "daisyding0806",
    "262145473",
    "Fannie555",
]

AB = os.environ.get(
    "AGENT_BROWSER_BIN",
    "/home/zhaoyu/.config/Vagent/runtime-home/agent-browser/agent-browser",
)

SEARCH_URL = "https://www.xiaohongshu.com/search_result?keyword={}&source=web_explore_feed"

EXTRACT_JS = r"""
(() => {
  const seen = new Set();
  const out = [];
  document.querySelectorAll('a[href*="/user/profile/"]').forEach(a => {
    const href = a.getAttribute('href') || '';
    const m = href.match(/user\/profile\/([^?]+)/);
    if (!m || seen.has(m[1])) return;
    seen.add(m[1]);
    const card = a.closest('.note-item') || a.closest('.user') || a.parentElement?.parentElement;
    const text = (card?.innerText || a.innerText || '').slice(0, 400);
    const tm = text.match(/小红书号[：:]\s*([^\s\n]+)/);
    const tokenMatch = href.match(/xsec_token=([^&]+)/);
    out.push({
      user_id: m[1],
      handle_on_page: tm ? tm[1] : null,
      xsec_token: tokenMatch ? decodeURIComponent(tokenMatch[1]) : null,
      text: text.slice(0, 120),
      href: href.slice(0, 200)
    });
  });
  return JSON.stringify(out);
})()
"""


def run(*args: str, timeout: int = 60) -> str:
    env = os.environ.copy()
    env.setdefault("PATH", "/home/zhaoyu/.nvm/versions/node/v22.23.2/bin:" + env.get("PATH", ""))
    env.setdefault("AGENT_BROWSER_ENCRYPTION_KEY", "")
    result = subprocess.run(
        [AB, *args], capture_output=True, text=True, timeout=timeout, env=env
    )
    if result.returncode != 0:
        raise RuntimeError(f"agent-browser {args} failed: {result.stderr[:200]}")
    return result.stdout.strip()


def resolve(handle: str) -> dict:
    run("open", SEARCH_URL.format(handle))
    time.sleep(4)
    raw = run("eval", EXTRACT_JS)
    try:
        entries = json.loads(raw.strip('"').replace('\\"', '"'))
    except (json.JSONDecodeError, ValueError):
        try:
            entries = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return {"handle": handle, "error": f"unparseable eval output: {raw[:200]}"}

    exact = [e for e in entries if (e.get("handle_on_page") or "").lower() == handle.lower()]
    if exact:
        return {"handle": handle, **exact[0]}

    # 数字号可能不显示"小红书号："前缀，尝试把 handle 当页面文本匹配
    text_match = [
        e for e in entries if handle.lower() in (e.get("text") or "").lower()
    ]
    if text_match:
        return {"handle": handle, **text_match[0], "match": "text"}

    return {"handle": handle, "error": "no exact match", "candidates": entries[:6]}


def main() -> None:
    results = []
    for handle in HANDLES:
        try:
            result = resolve(handle)
        except Exception as exc:
            result = {"handle": handle, "error": str(exc)}
        print(f"# {handle}: {result.get('user_id') or result.get('error')}", file=sys.stderr)
        results.append(result)
    json.dump(results, sys.stdout, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()

# 补充：搜索页 HTML 抓不到「小红书号：」时，用 search_feeds 的候选作者反查主页 redId 精确匹配
