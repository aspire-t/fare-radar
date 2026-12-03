"""Fill config/bloggers.yaml from /tmp/resolved.json."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESOLVED = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/resolved.json")
CONFIG = ROOT / "config" / "bloggers.yaml"

results = json.loads(RESOLVED.read_text(encoding="utf-8"))
by_handle = {r["handle"]: r for r in results}

lines = [
    "# 小红书博主监控名单。",
    "# handle=小红书号，user_id=xsec_token 均由浏览器解析；未解析的条目留空。",
    "bloggers:",
]

for r in results:
    handle = r["handle"]
    user_id = r.get("user_id") or ""
    token = r.get("xsec_token") or ""
    name = r.get("name") or handle
    lines.append(
        f'  - handle: "{handle}"\n'
        f'    user_id: "{user_id}"\n'
        f'    name: "{name}"\n'
        f'    xsec_token: "{token}"'
    )

CONFIG.write_text("\n".join(lines) + "\n", encoding="utf-8")

unresolved = [r["handle"] for r in results if not r.get("user_id")]
print(f"written {len(results)} entries; unresolved: {unresolved}")
