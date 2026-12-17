import re
from dataclasses import replace

from fare_radar.cli import make_post
from fare_radar.models import Note
from fare_radar.notifier import WebhookNotifier, build_cards


def _note(blogger="博主A", title="杭州往返东京1k8", note_id="n1"):
    return Note(note_id, "uid", title, "tok")


def _note_with_context(context, **kwargs):
    return replace(_note(**kwargs), context=context)


def _feishu_content(notes, **kwargs):
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p), **kwargs)
    n.send_notes("t", notes, {"uid": "博主A"})
    return posted[0]["card"]["elements"][0]["text"]["content"]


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


MAYDAY_NOTE = Note("609a42f4" + "0" * 16, "u1", "27年正五一上海往返美国4299", "t")
NORMAL_NOTE = Note("60a00000" + "0" * 16, "u1", "上海往返日本2600", "t")


def test_feishu_payload_has_mayday_mark():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一",))
    n.send_notes("t", [MAYDAY_NOTE, NORMAL_NOTE], {"u1": "博主"})
    text = str(posted[0])
    assert "🔥五一" in text
    assert text.index("🔥五一") < text.index("上海往返日本2600")


def test_wecom_payload_has_mayday_mark():
    posted = []
    n = WebhookNotifier("wecom", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一",))
    n.send_notes("t", [MAYDAY_NOTE], {"u1": "博主"})
    assert "🔥五一" in str(posted[0])


def test_dingtalk_payload_has_mayday_mark():
    posted = []
    n = WebhookNotifier("dingtalk", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一",))
    n.send_notes("t", [MAYDAY_NOTE], {"u1": "博主"})
    assert "🔥五一" in str(posted[0])


def test_no_config_no_mark():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("t", [MAYDAY_NOTE], {"u1": "博主"})
    assert "🔥" not in str(posted[0])


def test_multiple_holidays_each_marked():
    oct_note = Note("60b00000" + "0" * 16, "u1", "27年国庆意大利4400", "t")
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p),
                        highlight_travel=("2027-五一", "2027-国庆"))
    n.send_notes("t", [MAYDAY_NOTE, oct_note], {"u1": "博主"})
    text = str(posted[0])
    assert "🔥五一" in text and "🔥国庆" in text


def test_feishu_context_below_title_before_blogger():
    content = _feishu_content([_note_with_context("我在某程看到2600，分享给大家")])
    assert content.index("杭州往返东京1k8") < content.index("我在某程看到2600") < content.index("博主A")


def test_feishu_context_is_grey_text():
    content = _feishu_content([_note_with_context("我在某程看到2600")])
    assert re.search(r"<font color=['\"]grey['\"]>[^<]*我在某程看到2600", content)


def test_feishu_no_context_keeps_original_card():
    content = _feishu_content([_note()])
    assert "杭州往返东京1k8" in content
    assert "博主A" in content
    assert content.count("<font") == 1


def test_feishu_blank_context_keeps_original_card():
    content = _feishu_content([_note_with_context("   \n  ")])
    assert content.count("<font") == 1


def test_feishu_context_truncated_to_200_chars():
    content = _feishu_content([_note_with_context("飞" * 250)])
    match = re.search(r"<font color=['\"]grey['\"]>(飞+…?)<", content)
    assert match
    assert len(match.group(1)) == 201
    assert match.group(1).endswith("…")


def test_feishu_context_cleans_tags_and_whitespace():
    content = _feishu_content([_note_with_context("#机票[话题]#\n上海 <特价>  往返\n日本")])
    assert "#" not in content
    assert "上海 <特价>" not in content
    assert "上海" in content and "日本" in content
    assert "&lt;特价&gt;" in content
    assert any("上海 &lt;特价&gt; 往返 日本" in line for line in content.split("\n"))


def test_wecom_and_dingtalk_unchanged_with_context():
    note = _note_with_context("正文不该出现在这里")
    for platform, key, field in (("wecom", "markdown", "content"), ("dingtalk", "markdown", "text")):
        posted = []
        n = WebhookNotifier(platform, "https://h", None, lambda u, p: posted.append(p))
        n.send_notes("t", [note], {"uid": "博主A"})
        assert "正文不该出现在这里" not in posted[0][key][field]
