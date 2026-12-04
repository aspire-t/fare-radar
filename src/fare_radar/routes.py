from __future__ import annotations

ORIGIN_KEYWORDS: tuple[str, ...] = (
    "江浙沪",
    "长三角",
    "华东",
    "上海",
    "杭州",
    "南京",
    "苏州",
    "无锡",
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
    "江苏",
    "浙江",
    "虹桥",
    "浦东",
    "北京",
    "广州",
    "深圳",
    "天津",
    "成都",
    "重庆",
    "大湾区",
    "全国",
    "多地",
    "多城市",
    "多城",
    "北上广深",
)

DEST_KEYWORDS: tuple[str, ...] = (
    "香港",
    "日本",
    "东京",
    "大阪",
    "韩国",
    "泰国",
    "清迈",
    "新加坡",
    "越南",
    "菲律宾",
    "印尼",
    "巴厘岛",
    "马来西亚",
    "柬埔寨",
    "暹粒",
    "缅甸",
    "欧洲",
    "意大利",
    "英国",
    "法国",
    "德国",
    "西班牙",
    "美国",
    "澳洲",
    "澳大利亚",
    "新西兰",
    "俄罗斯",
    "土耳其",
    "埃及",
    "肯尼亚",
    "中亚",
    "马代",
    "马尔代夫",
    "宿务",
    "贝加尔湖",
    "海参崴",
    "奥克兰",
    "伦敦",
    "新疆",
    "日韩",
    "东南亚",
)

SHARED_KEYWORDS: frozenset[str] = frozenset({"香港"})


def _dedup_overlaps(matched: list[str]) -> list[str]:
    return [
        word for word in matched
        if not any(word != other and word in other for other in matched)
    ]


def parse_route(title: str) -> tuple[list[str], list[str]]:
    if not title:
        return [], []
    origins = [k for k in ORIGIN_KEYWORDS if k not in SHARED_KEYWORDS and k in title]
    dests = [k for k in DEST_KEYWORDS if k in title]
    return _dedup_overlaps(origins), _dedup_overlaps(dests)
