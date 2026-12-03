from fare_radar.filter import is_priority
from fare_radar.models import Note
from fare_radar.notifier import WebhookNotifier


def _n(title, nid="n1"):
    return Note(nid, "uid", title, "tok")


def _card_content(notes):
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("测试", notes, names={"uid": "博主A"})
    return posted[0]["card"]["elements"][0]["text"]["content"]


def test_star_requires_zheng_festival_and_shanghai():
    assert is_priority("正五一上海往返美国4299")
    assert is_priority("27正国庆上海 美国往返5900")


def test_no_star_with_only_zheng_festival():
    assert not is_priority("正春节 南京往返新疆2200")


def test_no_star_with_only_shanghai():
    assert not is_priority("27年五一 上海往返巴厘岛 2600")


def test_no_star_with_only_no_leave():
    assert not is_priority("国庆不请假 上海往返巴黎")


def test_priority_note_gets_star():
    content = _card_content([_n("正五一上海往返美国4299")])
    assert content.startswith("**⭐")


def test_normal_note_has_no_star():
    content = _card_content([_n("27五一 北京3300往返欧洲 速度")])
    assert not content.startswith("**⭐")
