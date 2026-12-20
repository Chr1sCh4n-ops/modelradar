"""评测代次与 Progress 代次的唯一判断口径。

此前「同版本」有五种写法（完整相等、首位大版本、SQL substr、忽略沿用行、
展示层各自复算），跨小版本时同一件事会得到不同结论。这里只保留两件事：

    规范值   = 去掉空白与 ``v`` 前缀的版本串（``v1`` 与 ``1`` 是同一代）。
    关系     = same / minor / major / unknown；
               minor 只认**修订段**差异（major.minor 相同，如 5.0.1→5.0.2）。

各消费场景只调用下面四个策略函数，不再自己写比较：

    carry_compatible     沿用：same + 修订内
    diff_compatible      差分/累计/回溯/周变化：same + 修订内
    history_compatible   旧版→新版同档对比：same + 修订内
    same                 现役统计：只 same

只有一侧未知才是 unknown；两侧都空按老数据同一代处理。

2026-12-20 口径收紧（评分标准跳档实证）：AA 从 5.0.2 换 5.1 时同名同档
中位 -3 分、区间 [-5,0]（87 档），是评分标准整体下移，不是模型涨跌；而
5.0.1→5.0.2 重测中位 0 分、区间 [-1,+1]（124 档）。因此 minor 不再是
"首位大版本相同"，而是"前两段（major.minor）相同"；跨中段（5.0.2→5.1）
一律 major，沿用、差分、同档对比同步隔离。
"""
from __future__ import annotations

SAME = "same"
MINOR = "minor"
MAJOR = "major"
UNKNOWN = "unknown"


def normalize(value) -> str | None:
    """版本写入与比较前的唯一规范化：去空白与 ``v`` 前缀。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[1:] if text[:1] in ("v", "V") else text


def relation(a, b) -> str:
    """两个版本的关系。

    两侧都未知按同一代处理（老快照没有该字段）：判不出差异就不该把整段历史丢掉。
    只有一侧未知才是 unknown —— 那才是真正无法比较。

    minor 只认修订段：前两段相同（5.0.1→5.0.2）是重测，读数可比；跨中段
    （5.0.2→5.1）AA 会整体改评分标准（2026-12-20 实测中位 -3 分），按 major 隔离。
    """
    a, b = normalize(a), normalize(b)
    if a is None and b is None:
        return SAME
    if not a or not b:
        return UNKNOWN
    if a == b:
        return SAME
    return MINOR if a.split(".")[:2] == b.split(".")[:2] else MAJOR


def same(a, b) -> bool:
    """只认完整同版：现役统计与沿用行的统计门槛。"""
    return relation(a, b) == SAME


def carry_compatible(a, b) -> bool:
    """撤榜行能否沿用：完整同版或仅修订段不同（5.0.1→5.0.2 可，5.0.2→5.1 不可）。"""
    return relation(a, b) in (SAME, MINOR)


def diff_compatible(a, b) -> bool:
    """能否做分数/成本/耗时的差分与累计：完整同版或仅修订段不同。"""
    return relation(a, b) in (SAME, MINOR)


def history_compatible(a, b) -> bool:
    """旧版→新版同档对比：完整同版或仅修订段不同。"""
    return relation(a, b) in (SAME, MINOR)
