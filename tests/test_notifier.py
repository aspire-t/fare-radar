from fare_radar.models import Note
from fare_radar.notifier import WebhookNotifier, chunk_notes


def test_chunking_and_all_or_nothing():
    notes = [Note(str(i), "4304988717", f"标题{i}", "tok") for i in range(21)]
    chunks = chunk_notes(notes)
    assert [len(c) for c in chunks] == [20, 1]


def test_wecom_payload_is_markdown():
    posted = []
    n = WebhookNotifier("wecom", "https://h", None, lambda u, p: posted.append((u, p)))
    n.send("标题", ["· 博主A｜标题一｜https://x"])
    assert "markdown" in posted[0][1]


def test_dingtalk_secret_signs_url():
    posted = []
    n = WebhookNotifier("dingtalk", "https://h?access_token=x", "SEC", lambda u, p: posted.append((u, p)))
    n.send("标题", ["行"])
    assert "sign=" in posted[0][0]


def test_feishu_alert_has_no_markdown_asterisks():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send("机票助手 登录失效", ["请重新扫码登录"])
    text = posted[0]["content"]["text"]
    assert "**" not in text
    assert text.startswith("机票助手 登录失效")
