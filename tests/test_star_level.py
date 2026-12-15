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


def test_backward_compatible_single_arg():
    assert star_level("正五一上海往返美国4299") == 5
    assert star_level("27年五一 上海往返巴厘岛 2600") == 2


def test_no_leave_only_in_title():
    assert star_level("国庆不请假 上海往返巴黎") == 4
    assert star_level("27年五一 上海往返巴厘岛", "专心于分享少请假、不请假的旅行思路！") == 2
    assert star_level("27年五一 上海往返巴厘岛", "正春节不请假往返只要1k1") == 2


def test_leave_patterns_detected():
    ctx_variants = [
        "请3玩7天，3.1k",
        "请1.5玩6，广州-东京 2k3",
        "请4休9方案",
        "10.3-10.9 请2天假，含税往返2.5k",
        "这个也需要请假，都是全日空直飞",
        "请假时间也不算少，适合年假多的朋友",
    ]
    for ctx in ctx_variants:
        assert star_level("正五一上海往返美国4299", ctx) == 3, ctx


def test_negative_leave_phrases_not_matched():
    for ctx in ("完全不请假", "不用请假", "无需请假", "少请假"):
        assert star_level("正五一上海往返美国4299", ctx) == 5, ctx


def test_screenshot_case():
    title = "27年五一，上海3.1k巴厘岛直飞！ 2.6k中转"
    ctx = "1️⃣上海巴厘岛，5.3去5.10回，请3玩7天，3.1k"
    assert star_level(title, ctx) == 2


def test_card_uses_context_as_context_not_title():
    posted = []
    n = WebhookNotifier("feishu", "https://h", None, lambda u, p: posted.append(p))
    note = Note("n1", "uid", "27年五一 上海往返巴厘岛", "t",
                "专心于分享少请假、不请假的旅行思路！")
    n.send_notes("t", [note], {"uid": "A"})
    text = posted[0]["card"]["elements"][0]["text"]["content"]
    assert text.startswith("**⭐⭐ ")


def test_region_in_context_still_counts():
    # 标题有节假日无地区词，正文补出上海 → 仍应 2 星（正文补地区功能不能失效）
    title = "✈️快！元旦、春节含税800+起往返俄罗斯！"
    ctx = "多城市出发！上海=海参崴，元旦，1k！"
    assert star_level(title, ctx) == 2


def test_leave_hua_matches():
    assert star_level("正五一上海往返美国4299", "请假的话就选这个") == 3
