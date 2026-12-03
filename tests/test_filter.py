from fare_radar.filter import is_flight_related


def test_flight_keyword_hit():
    assert is_flight_related("上海往返东京1k8又有了")
    assert is_flight_related("南航直飞悉尼特价")
    assert is_flight_related("埃塞航套票! 7.5k串联美加墨")


def test_price_with_k_hit():
    assert is_flight_related("27年五一，上海4.4k西班牙、南法")
    assert is_flight_related("正国庆不请假！上海北京2.4k曼谷 泰航早鸟")


def test_plain_number_price_hit():
    assert is_flight_related("正五一 长三角东京 2600")
    assert is_flight_related("正春节 北京俄罗斯2800")
    assert is_flight_related("北京日本跨年1800")


def test_year_is_not_price():
    assert not is_flight_related("2027年计划清单")


def test_non_flight_travel_note_filtered_out():
    assert not is_flight_related("从金字塔到红海，我在法老的国度穿越时空")
    assert not is_flight_related("深圳打工人 周末特种兵 槟城爽吃榴莲")


def test_km_is_not_price():
    assert not is_flight_related("万事达卡匹配耀出行 白嫖50km接送机")
