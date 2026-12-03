from fare_radar.filter import is_priority, match_scope


def test_region_hit():
    assert match_scope("上海往返东京1k8")
    assert match_scope("江浙沪 正国庆往返意大利4400")
    assert match_scope("杭州澳洲直飞往返3400起")
    assert match_scope("长三角出发 欧洲往返3k9")
    assert match_scope("浦东机场出发 曼谷1k2")


def test_holiday_hit():
    assert match_scope("正春节 南京往返新疆2200")
    assert match_scope("清明特种兵 埃及3800")
    assert match_scope("端午 HK 往返 900")


def test_scope_miss():
    assert not match_scope("从金字塔到红海，我在法老的国度穿越时空")
    assert not match_scope("成都往返曼谷1.6k")


def test_priority_requires_zheng_and_shanghai():
    assert is_priority("正春节 上海往返新疆2200")
    assert is_priority("27正国庆上海 美国往返5900")
    assert is_priority("正五一上海往返美国4299")


def test_priority_false_without_shanghai():
    assert not is_priority("正春节 南京往返新疆2200")


def test_priority_false_without_zheng():
    assert not is_priority("27年五一 上海往返巴厘岛 2600")
    assert not is_priority("国庆不请假 上海往返巴黎")
    assert not is_priority("元旦 杭州澳洲直飞往返3400起")
