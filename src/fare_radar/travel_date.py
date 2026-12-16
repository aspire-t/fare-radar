from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")

# 农历节日的公历日期（月, 日），只覆盖数据中实际出现的年份；超出用近似值
_LUNAR_DATES: dict[str, dict[int, tuple[int, int]]] = {
    "春节": {2026: (2, 17), 2027: (2, 6)},
    "端午": {2026: (6, 19), 2027: (6, 9)},
    "中秋": {2026: (9, 25), 2027: (9, 15)},
}
_LUNAR_FALLBACK = {"春节": (2, 6), "端午": (6, 9), "中秋": (9, 15)}
_FIXED_DATES: dict[str, tuple[int, int]] = {
    "元旦": (1, 1),
    "清明": (4, 5),
    "五一": (5, 1),
    "国庆": (10, 1),
}
_HOLIDAY_NAMES = ("春节", "清明", "五一", "端午", "中秋", "国庆", "元旦")


@dataclass(frozen=True)
class TravelDate:
    year: int
    holiday: str

    @property
    def value(self) -> str:
        return f"{self.year}-{self.holiday}"

    @property
    def label(self) -> str:
        return f"{self.year} {self.holiday}"


def _holiday_date(holiday: str, year: int) -> date:
    if holiday in _FIXED_DATES:
        month, day = _FIXED_DATES[holiday]
    else:
        month, day = _LUNAR_DATES.get(holiday, {}).get(year, _LUNAR_FALLBACK[holiday])
    return date(year, month, day)


def _find_holiday(title: str) -> str | None:
    found = [
        (title.index(name), name)
        for name in _HOLIDAY_NAMES
        if name in title or f"正{name}" in title
    ]
    if not found:
        return None
    found.sort()
    return found[0][1]


def _find_year(title: str) -> int | None:
    # 四位年份（20xx） anywhere in title；两位年份必须带「年」或紧贴节日，避免把价格当年份
    m = re.search(r"(?<![\d.¥￥])20\d{2}(?![\d.元块刀kK])", title)
    if m:
        year = int(m.group(0))
        if 2026 <= year <= 2030:
            return year
    m = re.search(r"\d{2}年", title)
    if not m:
        m = re.search(r"\d{2}\s*(?=正?(?:" + "|".join(_HOLIDAY_NAMES) + r"))", title)
    if not m:
        return None
    year = 2000 + int(m.group(0)[:2])
    return year if 2026 <= year <= 2030 else None


def parse_travel_date(title: str, published_at: datetime | None) -> TravelDate | None:
    holiday = _find_holiday(title)
    if holiday is None:
        return None

    year = _find_year(title)
    if year is not None:
        return TravelDate(year, holiday)

    if published_at is None:
        return None
    holiday_day = _holiday_date(holiday, published_at.year)
    candidate = published_at.date()
    if candidate > holiday_day:
        return TravelDate(published_at.year + 1, holiday)
    return TravelDate(published_at.year, holiday)


def highlighted_label(
    title: str, published_at: datetime | None, targets: tuple[str, ...]
) -> str | None:
    """命中 targets 中任一出行时间则返回节日名，否则 None。"""
    if not targets:
        return None
    td = parse_travel_date(title, published_at)
    if td is None:
        return None
    return td.holiday if td.value in targets else None
