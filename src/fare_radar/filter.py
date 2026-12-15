from __future__ import annotations

import re

# 机票核心词：出现任意一个即认为相关
FLIGHT_KEYWORDS = (
    "机票",
    "往返",
    "直飞",
    "转机",
    "航班",
    "航空",
    "里程",
    "舱",
    "飞",
    "⇆",
    "机场",
)

# 带 k/K 的价格（排除 km 这类单位）
_PRICE_K_RE = re.compile(r"\d[\d.,]*\s*[kK](?![mM])")
# 货币符号或「N元」
_PRICE_UNIT_RE = re.compile(r"[¥￥]|\d+\s*元")
# 纯数字价格：3-5 位连续数字，排除 20xx 年份
_PLAIN_NUMBER_RE = re.compile(r"(?<![\d.])(\d{3,5})(?![\d.])")


def _has_plain_price(text: str) -> bool:
    for match in _PLAIN_NUMBER_RE.finditer(text):
        value = match.group(1)
        if len(value) == 4 and value.startswith("20"):
            continue  # 2027 这类年份不算价格
        return True
    return False


def is_flight_related(title: str) -> bool:
    if not title:
        return False
    if any(keyword in title for keyword in FLIGHT_KEYWORDS):
        return True
    if _PRICE_K_RE.search(title) or _PRICE_UNIT_RE.search(title):
        return True
    return _has_plain_price(title)


# 江浙沪周边出发地 / 区域词
REGION_KEYWORDS = (
    "江浙沪",
    "上海",
    "杭州",
    "南京",
    "无锡",
    "苏州",
    "宁波",
    "常州",
    "嘉兴",
    "绍兴",
    "南通",
    "温州",
    "合肥",
    "扬州",
    "徐州",
    "义乌",
    "昆山",
    "长三角",
    "华东",
    "江苏",
    "浙江",
    "虹桥",
    "浦东",
    "全国",
    "多地",
    "多城市",
    "多城",
)

# 节假日词
HOLIDAY_KEYWORDS = (
    "春节",
    "清明",
    "五一",
    "端午",
    "中秋",
    "国庆",
    "元旦",
    "寒假",
    "暑假",
)

# 重点标记：正节日（需同时命中「上海」才标星）
PRIORITY_KEYWORDS = (
    "正春节",
    "正清明",
    "正五一",
    "正端午",
    "正中秋",
    "正国庆",
    "正元旦",
)


def has_region(text: str) -> bool:
    """文本中是否出现地区词（含全国/多城市这类表述）。"""
    if not text:
        return False
    return any(k in text for k in REGION_KEYWORDS)


def match_scope(title: str) -> bool:
    """命中江浙沪周边出发地，或命中节假日，任一即可。"""
    if not title:
        return False
    return has_region(title) or any(k in title for k in HOLIDAY_KEYWORDS)


def is_priority(title: str) -> bool:
    """重点笔记：正节日 且 上海出发。"""
    return star_level(title) >= 5


# 江浙沪核心区域（含上海）
_JZH_CORE = (
    "江浙沪",
    "长三角",
    "华东",
    "江苏",
    "浙江",
    "虹桥",
    "浦东",
    "全国",
    "多地",
    "多城市",
    "多城",
)
# 江浙沪其他城市
_JZH_OTHER = (
    "杭州",
    "南京",
    "无锡",
    "苏州",
    "宁波",
    "常州",
    "嘉兴",
    "绍兴",
    "南通",
    "温州",
    "合肥",
    "扬州",
    "徐州",
    "义乌",
    "昆山",
)


_LEAVE_PATTERNS = (
    re.compile(r"请\s*\d+(?:\.\d+)?\s*天?\s*(?:假|玩|休)"),
    re.compile(r"请假\s*(?:时间|天|的?话)"),
    re.compile(r"需要请假"),
    re.compile(r"请\s*\d+\s*玩\s*\d+"),
)


def _needs_leave(context: str) -> bool:
    return any(pattern.search(context) for pattern in _LEAVE_PATTERNS)


def star_level(title: str, context: str = "") -> int:
    """星级分级，5 星最强（正节日 + 上海）。无星为 1。

    "不请假"卖点只认标题；正文出现请假信号时取消 5★/4★ 资格，保底 3★。
    """
    if not title:
        return 1
    text = f"{title} {context}"
    has_zheng = any(k in title for k in PRIORITY_KEYWORDS)  # 正节日只认标题
    has_shanghai = "上海" in text
    has_no_leave = "不请假" in title  # 卖点只认标题，避免正文签名误判
    has_jzh = any(k in text for k in _JZH_CORE + _JZH_OTHER)
    has_holiday = any(k in text for k in HOLIDAY_KEYWORDS)
    needs_leave = _needs_leave(context)

    if has_zheng and has_shanghai and not needs_leave:
        return 5
    if (
        (has_zheng and has_jzh and not needs_leave)
        or (has_no_leave and has_shanghai and not needs_leave)
    ):
        return 4
    if has_zheng:
        return 3
    if has_holiday and (has_shanghai or has_jzh):
        return 2
    return 1
