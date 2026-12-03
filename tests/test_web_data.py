from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from fare_radar.web_data import published_at_from_note_id, filter_notes, sort_notes

TZ = ZoneInfo("Asia/Shanghai")


def test_published_at_from_note_id():
    dt = published_at_from_note_id("609a42f4000000000100956b")
    assert dt == datetime(2021, 5, 11, 16, 40, 20, tzinfo=TZ)


def test_invalid_note_id_returns_none():
    assert published_at_from_note_id("nothex!!!!") is None
    assert published_at_from_note_id("00000000" + "0" * 16) is None  # 1970, too old


def test_filter_by_blogger_and_date_range():
    rows = [
        {"note_id": "609a42f4" + "0" * 16, "blogger_user_id": "A", "published_at": datetime(2021, 5, 11, 16, 40, tzinfo=TZ)},
        {"note_id": "60a00000" + "0" * 16, "blogger_user_id": "B", "published_at": datetime(2021, 5, 16, 1, 8, tzinfo=TZ)},
        {"note_id": "bad", "blogger_user_id": "A", "published_at": None},
    ]
    out = filter_notes(rows, blogger_id="A", start=date(2021, 5, 1), end=date(2021, 5, 11))
    assert len(out) == 1 and out[0]["blogger_user_id"] == "A"


def test_date_range_inclusive():
    rows = [{"note_id": "609a42f4" + "0" * 16, "published_at": datetime(2021, 5, 11, 10, tzinfo=TZ)}]
    assert len(filter_notes(rows, None, date(2021, 5, 11), date(2021, 5, 11))) == 1


def test_open_ended_range():
    rows = [
        {"note_id": "609a42f4" + "0" * 16, "published_at": datetime(2021, 5, 11, 16, 40, tzinfo=TZ)},
        {"note_id": "60a00000" + "0" * 16, "published_at": datetime(2021, 5, 16, 1, 8, tzinfo=TZ)},
    ]
    assert len(filter_notes(rows, None, date(2021, 5, 12), None)) == 1
    assert len(filter_notes(rows, None, None, date(2021, 5, 12))) == 1


def test_unknown_time_excluded_from_filter():
    rows = [
        {"note_id": "bad", "published_at": None},
        {"note_id": "609a42f4" + "0" * 16, "published_at": datetime(2021, 5, 11, tzinfo=TZ)},
    ]
    assert len(filter_notes(rows, None, None, None)) == 2  # 全部时保留
    assert len(filter_notes(rows, None, date(2021, 1, 1), None)) == 1  # 有时间筛选时排除
    assert sort_notes(rows)[-1]["note_id"] == "bad"  # 排最后
