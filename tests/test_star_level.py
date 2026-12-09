from fare_radar.filter import star_level
from fare_radar.models import Note
from fare_radar.notifier import WebhookNotifier


def test_five_stars_zheng_plus_shanghai():
    assert star_level("正五一上海往返美国4299") == 5
    assert star_level("27正国庆上海 美国往返5900") == 5


def test_four_stars_zheng_plus_jiangzhehu():
    assert star_level("江浙沪 正国庆往返意大利4400") == 4
    assert star_level("正五一 长三角东京 2600") == 4
    assert star_level("正春节 南京往返新疆2200") == 4


def test_four_stars_no_leave_plus_shanghai():
    assert star_level("国庆不请假 上海往返巴黎") == 4


def test_zheng_outside_region_gets_three_stars():
    # 正节日但外地起飞：给 3 星
    assert star_level("正春节 北京俄罗斯2800") == 3
    assert star_level("正国庆日本东京") == 3


def test_two_stars_holiday_plus_region():
    assert star_level("27年五一 上海往返巴厘岛 2600") == 2
    assert star_level("元旦 杭州澳洲直飞往返3400起") == 2


def test_one_star_otherwise():
    assert star_level("27五一 北京3300往返欧洲 速度") == 1


def _card(title):
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    n.send_notes("t", [Note("n1", "uid", title, "tok")], names={"uid": "A"})
    return posted[0]["card"]["elements"][0]["text"]["content"]


def test_card_renders_five_stars():
    assert _card("正五一上海往返美国4299").startswith("**⭐⭐⭐⭐⭐")


def test_card_renders_four_stars():
    assert _card("江浙沪 正国庆往返意大利4400").startswith("**⭐⭐⭐⭐")


def test_card_renders_two_stars():
    assert _card("27年五一 上海往返巴厘岛 2600").startswith("**⭐⭐")


def test_card_renders_three_stars_for_zheng_outside():
    assert _card("正春节 北京俄罗斯2800").startswith("**⭐⭐⭐")
