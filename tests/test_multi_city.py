from fare_radar.filter import match_scope, star_level


def test_multi_city_counts_as_region_for_scope():
    assert match_scope("多地往返土耳其只要1400！")
    assert match_scope("全国2.5k往返澳洲")
    assert match_scope("多城市出发 曼谷1k2")


def test_multi_city_plus_holiday_is_two_stars():
    assert star_level("春节多地往返马代4K") == 2
    assert star_level("元旦全国联运往返马累4k") == 2


def test_multi_city_without_holiday_stays_one_star():
    assert star_level("多地往返土耳其只要1400！") == 1


def test_title_without_region_or_holiday_still_out_of_scope():
    assert not match_scope("晚安各位")


def test_example_note_without_region_word_not_starred():
    # 这条标题里没有地区词，即使正文写「多城市出发」也拿不到星
    assert star_level("✈️快！元旦、春节含税800+起往返俄罗斯！") == 1
