from fare_radar.routes import parse_route, ORIGIN_KEYWORDS, DEST_KEYWORDS


def test_parse_route_normal():
    assert parse_route("27年五一 上海往返巴厘岛 2600") == (["上海"], ["巴厘岛"])


def test_parse_route_two_words_before_separator():
    origins, dests = parse_route("上海巴厘岛偏国庆 2600往返")
    assert "上海" in origins and "巴厘岛" in dests


def test_multiple_origins():
    origins, dests = parse_route("大湾区 江浙沪 圣诞跨年去澳洲直飞往返2.7k")
    assert "大湾区" in origins and "江浙沪" in origins
    assert "澳洲" in dests


def test_no_route():
    assert parse_route("燃油继续涨 应该1月要跌") == ([], [])


def test_shared_keyword_goes_to_dest_only():
    assert parse_route("香港飞东京单程160港币") == ([], ["香港", "东京"])
    assert parse_route("乐桃大湾区往返香港小促最低300hk") == (["大湾区"], ["香港"])


def test_dedup_and_order():
    origins, dests = parse_route("上海往返上海 日本")
    assert origins.count("上海") == 1
    assert "日本" in dests


def test_keywords_are_nonempty():
    assert len(ORIGIN_KEYWORDS) > 10
    assert len(DEST_KEYWORDS) > 10


def test_overlapping_keywords_keep_longest():
    origins, _ = parse_route("多城市往返日本")
    assert "多城市" in origins
    assert "多城" not in origins


def test_missing_region_keywords():
    for word in ("江苏", "浙江", "虹桥", "浦东"):
        assert word in ORIGIN_KEYWORDS
