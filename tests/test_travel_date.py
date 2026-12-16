from datetime import datetime
from zoneinfo import ZoneInfo

from fare_radar.travel_date import highlighted_label, parse_travel_date

TZ = ZoneInfo("Asia/Shanghai")


def test_explicit_years():
    titles = (
        ("27年五一 上海往返巴厘岛", datetime(2026, 11, 1, tzinfo=TZ)),
        ("27五一 北京3300往返欧洲", datetime(2026, 11, 1, tzinfo=TZ)),
        ("2027 上海五一直飞", datetime(2026, 3, 15, tzinfo=TZ)),  # 推断会得 2026，只有显式年份才对
    )
    for title, published in titles:
        d = parse_travel_date(title, published)
        assert d is not None and d.year == 2027 and d.holiday == "五一"
        assert d.value == "2027-五一" and d.label == "2027 五一"


def test_normalized_zheng_holiday():
    d = parse_travel_date("正国庆 北京中亚直飞2600", datetime(2026, 11, 1, tzinfo=TZ))
    assert d.holiday == "国庆" and d.label == "2027 国庆"


def test_infer_year_future_holiday():
    d = parse_travel_date("五一 上海往返东京", datetime(2026, 11, 1, tzinfo=TZ))
    assert d.year == 2027 and d.holiday == "五一"


def test_infer_year_past_holiday():
    d = parse_travel_date("五一 上海往返东京", datetime(2026, 1, 15, tzinfo=TZ))
    assert d.year == 2026 and d.holiday == "五一"


def test_multiple_holidays_take_first():
    d = parse_travel_date("27年元旦五一往返伦敦", datetime(2026, 11, 1, tzinfo=TZ))
    assert d.holiday == "元旦"


def test_no_holiday():
    assert parse_travel_date("2.3K直飞往返悉尼", None) is None


def test_no_published_at_no_explicit_year():
    assert parse_travel_date("五一 上海往返东京", None) is None


def test_plain_number_not_treated_as_year():
    d = parse_travel_date("正国庆 北京中亚直飞2600", datetime(2026, 11, 1, tzinfo=TZ))
    assert d.year == 2027


NOW = datetime(2026, 12, 15, tzinfo=TZ)


def test_highlighted_label_matches():
    assert highlighted_label("27年正五一上海往返美国4299", NOW, ("2027-五一",)) == "五一"
    assert highlighted_label("27年国庆意大利", NOW, ("2027-五一", "2027-国庆")) == "国庆"


def test_highlighted_label_no_match():
    assert highlighted_label("上海往返日本2600", NOW, ("2027-五一",)) is None
    assert highlighted_label("27年正五一上海往返美国", NOW, ("2027-国庆",)) is None


def test_highlighted_label_empty_targets():
    assert highlighted_label("27年正五一上海往返美国", NOW, ()) is None
    assert highlighted_label("27年正五一上海往返美国", NOW, ("  ",)) is None


def test_highlighted_label_unknown_time():
    # 标题无年份、发布时间未知 → 无法推断年份，不命中
    assert highlighted_label("正五一上海往返美国", None, ("2027-五一",)) is None


def test_highlighted_label_typo_config():
    assert highlighted_label("27年正五一上海往返美国", NOW, ("2027-不存在的节日",)) is None


def test_price_not_treated_as_year():
    # 2025元 是价格不是年份 → 回落按发布时间推断（2026-12 发布 → 2027 五一）
    d = parse_travel_date("正五一上海往返曼谷2025元", datetime(2026, 12, 15, tzinfo=TZ))
    assert d.year == 2027 and d.holiday == "五一"


def test_normal_four_digit_year_still_parsed():
    d = parse_travel_date("2027年五一上海往返美国", datetime(2026, 12, 15, tzinfo=TZ))
    assert d.year == 2027 and d.holiday == "五一"


def test_new_year_does_not_resolve_to_past():
    # 1月15日提元旦 → 已过去的元旦，应滚到下一年
    d = parse_travel_date("元旦上海往返东京", datetime(2027, 1, 15, tzinfo=TZ))
    assert d.year == 2028 and d.holiday == "元旦"


def test_new_year_same_day_still_current_year():
    # 元旦当天发布仍在当年
    d = parse_travel_date("元旦上海往返东京", datetime(2027, 1, 1, tzinfo=TZ))
    assert d.year == 2027 and d.holiday == "元旦"


def test_more_price_symbols_not_treated_as_year():
    for title in ("正五一上海往返曼谷¥2025", "正五一上海往返曼谷2025块", "正五一上海往返曼谷2025.5"):
        d = parse_travel_date(title, datetime(2026, 12, 15, tzinfo=TZ))
        assert d.year == 2027, title


def test_implausible_year_ignored():
    d = parse_travel_date("2000年五一上海往返美国", datetime(2026, 12, 15, tzinfo=TZ))
    assert d.year == 2027  # 2000 超出范围，按发布时间推断
