import re

from fare_radar.cli import make_post
from fare_radar.models import Note
from fare_radar.notifier import WebhookNotifier, build_cards


def _note(blogger="博主A", title="杭州往返东京1k8", note_id="n1"):
    return Note(note_id, "uid", title, "tok")


def test_feishu_payload_is_interactive_card_with_named_link():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("发现 1 条新机票", [_note()], names={"uid": "博主A"})
    payload = posted[0]
    assert payload["msg_type"] == "interactive"
    body = str(payload["card"])
    assert "杭州往返东京1k8" in body
    assert "博主A" in body


def test_feishu_title_comes_before_blogger_name():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("发现 1 条新机票", [_note(title="杭州往返东京1k8")], names={"uid": "博主A"})
    content = posted[0]["card"]["elements"][0]["text"]["content"]
    assert content.index("杭州往返东京1k8") < content.index("博主A")


def test_feishu_blogger_name_is_dimmed():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("发现 1 条新机票", [_note()], names={"uid": "博主A"})
    content = posted[0]["card"]["elements"][0]["text"]["content"]
    assert re.search(r"<font color=['\"]grey['\"]>[^<]*博主A", content)


def test_feishu_title_is_bold_first_line():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("发现 1 条新机票", [_note(title="杭州往返东京1k8")], names={"uid": "博主A"})
    content = posted[0]["card"]["elements"][0]["text"]["content"]
    assert content.startswith("**杭州往返东京1k8**")


def test_wecom_uses_markdown_named_link():
    posted = []
    n = WebhookNotifier("wecom", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("发现 1 条新机票", [_note()], names={"uid": "博主A"})
    content = posted[0]["markdown"]["content"]
    assert "[杭州往返东京1k8]" in content


def test_build_cards_splits_batches():
    notes = [_note(note_id=str(i)) for i in range(25)]
    posts = list(build_cards(notes))
    assert [len(p) for p in posts] == [20, 5]


def test_log_notifier_noop(caplog):
    post = make_post("")
    with caplog.at_level("INFO"):
        post("", {"msg_type": "text"})
    assert "notification(noop)" in caplog.text
