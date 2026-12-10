#!/usr/bin/env python3
"""气泡"任务耗时面积"编码与全局低分收缩：爬虫与渲染面共用的纯数学。

两件事写在一处，是因为它们必须在**同一份输入**上得出同一个数：

  · 任务耗时半径 —— 面积分数 .04+.96u，u 由 log10 耗时反比归一（越快越大）；
  · 全局低分收缩 λ —— 同族内"分数掉多少、面积就该跟着掉多少"的一次最小二乘。

爬虫算一次 λ 发布到载荷，两张渲染面只消费；各自再算一遍就会出现
"状态栏收缩了、看板没收缩"这种只差几个像素、没人会当场发现的漂移。

来源：2026-11-06 用户要求任务耗时模式下低分档不再按同一条耗时曲线显得过大，
可用一个开关整体收缩；contract 见 README「气泡大小模式 · 低分收缩」。
"""
from __future__ import annotations

import math
import re

# 气泡尺寸：**面积**正比于输出速度，所以半径取 sqrt。
#   r = R_MAX · √(tok/tmax)，再用 R_MIN 兜住"看不见/点不到"的极端小值。
# 以前写的是 R_MIN + R_MAX·√x（4 + 11√x）—— 那个加性常数把面积编码破坏了：
# x=0.25 时面积占比 40%，而真比例应是 25%，中低值被系统性夸大约 1.6 倍。
# 纯 √ 之后只有落在下限以下的极小值才被兜底抬一下，误差可忽略。
# dashboard.html 里的两处半径公式必须与这里同构（各自的 R_MAX 随画布尺寸不同）。
R_MAX = 15.0
R_MIN = 2.0
# 按任务耗时模式的面积编码：最慢仍有 4% 面积，最快 100%。u 先做 log10 反比归一
# （与 x 轴成本轴同一种对数压缩），再按 TASK_AREA_POWER 平方压缩：任务耗时是
# 输出 token / TPS 的估算，长 reasoning 输出会把 2,000s+ 的长尾拉得很开；平方压的是
# log 位置（不是对秒数开根，那会被 log 归一化抵消）。下限 .2·R_MAX 让最慢点与
# 「没测到耗时」的 2px 空心环仍分得开。
TASK_MIN_FRACTION = 0.04
TASK_AREA_POWER = 2.0
TASK_R_MIN = 0.2 * R_MAX
R_MISSING = R_MIN

# 明确"不做推理"的档位。`minimal` / `min` / `low` 是**真实推理档**，必须留在拟合里；
# 归一口径：小写、去掉 `with fallback`、非字母数字切词。
_NO_REASONING_TIERS = {("non", "reasoning"), ("none",)}


def metric_number(value):
    """只认有限实数；布尔、NaN、Infinity 和字符串都算缺失。"""
    return (value if isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) else None)


def valid_task_time(value):
    """按任务耗时定大小只认有限正秒数；0、负值、布尔与非有限数都算缺失。"""
    v = metric_number(value)
    return v if v is not None and v > 0 else None


def task_area_fraction(value, tmin, tmax) -> float | None:
    """任务耗时 → 面积分数（.04–1）；任一输入无效返回 None。

    u = clamp((log10(tmax) − log10(t)) / (log10(tmax) − log10(tmin)), 0, 1)
    面积分数 = .04 + .96·u²。tmin == tmax（或域退化）时 u=.5、面积 .28，不偏袒。
    平方压的是 log 归一化后的位置：长 reasoning 输出的 2,000s+ 长尾不再占大片面积；
    对秒数开根会被 log 归一化抵消，不是这里要的效果。
    任一同一底数的对数结果相同：ln 与 log10 只差常数倍，在比值里约掉。
    """
    t = valid_task_time(value)
    lo, hi = metric_number(tmin), metric_number(tmax)
    if t is None or lo is None or hi is None or lo <= 0 or hi <= 0:
        return None
    if hi <= lo:
        u = 0.5
    else:
        u = (math.log10(hi) - math.log10(t)) / (math.log10(hi) - math.log10(lo))
    u = min(1.0, max(0.0, u)) ** TASK_AREA_POWER
    return TASK_MIN_FRACTION + (1.0 - TASK_MIN_FRACTION) * u


def task_radius(value, tmin, tmax) -> float:
    """按任务耗时编码面积：越快越大。缺耗时给 R_MISSING（由 JS 画成空心环）。

    r = R_MAX·√面积分数，夹在 [.2·R_MAX, R_MAX]。保留一位小数：
    这是**画出来的像素**，两位以上在小图上没有意义，还会让两面的属性串永远对不上。
    """
    fraction = task_area_fraction(value, tmin, tmax)
    if fraction is None:
        return R_MISSING
    return round(min(R_MAX, max(TASK_R_MIN, R_MAX * math.sqrt(fraction))), 1)


def task_radius_penalized(value, tmin, tmax, factor: float = 1.0) -> float:
    """任务耗时半径再乘全局低分倍率（乘在**面积**上，所以半径乘 √factor）。

    factor 夹在 [0, 1]：收缩只允许让低分档变小，不把任何档放大。
    下限仍是 TASK_R_MIN —— 它保证"最慢的真实点"与缺失点的空心环分得开；
    收缩把面积压到下限以下时半径停在下限，不再继续缩，这是可见性取舍。
    """
    fraction = task_area_fraction(value, tmin, tmax)
    if fraction is None:
        return R_MISSING
    f = metric_number(factor)
    f = 1.0 if f is None else min(1.0, max(0.0, f))
    return round(min(R_MAX, max(TASK_R_MIN, R_MAX * math.sqrt(fraction * f))), 1)


def _percentiles(values: list[float], higher_is_better: bool = True) -> list[float]:
    """平均秩百分位（1 = 最好），同值同分，输入顺序不影响结果。"""
    n = len(values)
    order = sorted(range(n), key=lambda i: values[i] if higher_is_better else -values[i])
    out = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and values[order[j + 1]] == values[order[i]]:
            j += 1
        pct = ((i + j) / 2 + 1) / n
        for k in range(i, j + 1):
            out[order[k]] = pct
        i = j + 1
    return out


def percentiles(values: list[float], higher_is_better: bool = True) -> list[float]:
    """公开的平均秩百分位（1 = 最好），供爬虫给每个模型写 TPS 百分位。"""
    return _percentiles(values, higher_is_better)


def tps_weight(pct, cap: float = 0.5) -> float:
    """TPS 保护权重：中位以上按百分位线性加到 1+cap；中位及以下不额外惩罚。"""
    p = metric_number(pct)
    if p is None:
        return 1.0
    p = min(1.0, max(0.0, p))
    return 1.0 + cap * max(0.0, (p - 0.5) / 0.5)


def display_task_time(row: dict) -> float | None:
    """面积与参考点共用的任务耗时：官方正数优先，否则派生估计。"""
    t = valid_task_time(row.get("task_s"))
    return t if t is not None else valid_task_time(row.get("task_est_s"))


def balanced_reference(rows: list[dict]) -> dict | None:
    """三维均衡参考点：智力↑、成本↓、任务耗时↓ 三项百分位的最弱项最高。

    这就是「甜区」的公式化定义：不允许两项很强去补偿一项很弱。百分位只用排名，
    全局、无单位、单调变换不变，单轴离群最多移动 1/n 个名次。
    候选只要求三项读数都存在（判断均衡的前提），不按档位/厂商/是否推理过滤；
    若 q 支配 p，q 的三项百分位都不低于 p，所以选出来的点天然落在 Pareto 前沿上。
    """
    cand = []
    for r in rows:
        index = metric_number(r.get("index"))
        cost = metric_number(r.get("apt_usd"))
        task = display_task_time(r)
        if index is None or index <= 0 or cost is None or cost <= 0 or task is None:
            continue
        cand.append((r, index, cost, task))
    if not cand:
        return None
    r_index = _percentiles([c[1] for c in cand], True)
    r_cost = _percentiles([c[2] for c in cand], False)
    r_time = _percentiles([c[3] for c in cand], False)
    best = None
    for (row, index, cost, task), pi, pc, pt in zip(cand, r_index, r_cost, r_time):
        weak = min(pi, pc, pt)
        harmonic = 3 / (1 / pi + 1 / pc + 1 / pt)
        key = (weak, harmonic, index, -cost, -task, str(row.get("name") or ""))
        if best is None or key > best[0]:
            best = (key, row, index, pi, pc, pt)
    _, row, index, pi, pc, pt = best
    return {
        "reference_index": index,
        "reference_name": row.get("name") or "",
        "reference_balance": round(min(pi, pc, pt), 4),
        "reference_percentiles": {
            "index": round(pi, 4), "cost": round(pc, 4), "time": round(pt, 4)},
        "reference_n": len(cand),
    }


def is_no_reasoning_tier(tier) -> bool:
    """明确不做推理的档位（`non-reasoning` / `none`）。

    空档位**不**算：名字里没写档位时无从判断，按"是推理档"参与拟合，
    宁可多含一个真实档，也不把无标注的普通模型踢出校准。
    """
    s = str(tier or "").lower().replace("with fallback", " ")
    toks = tuple(t for t in re.split(r"[^a-z0-9]+", s) if t)
    return toks in _NO_REASONING_TIERS


def _anchor_max(rows: list[dict], family: str) -> dict:
    """同族锚点：分数最高那档；同分取**最慢**，再同取名字最大的。

    三条键全用上是为了确定：同分同耗时的一族里，选谁当锚点不能取决于列表顺序，
    否则两份输入相同、顺序不同的数据会算出两个 λ。
    """
    members = [r for r in rows if r["family"] == family]
    return max(members, key=lambda r: (r["index"], r["task_s"], r["name"]))


def fit_task_size_penalty(rows: list[dict]) -> dict:
    """全局低分收缩 λ 的闭式最小二乘。

    输入行（画得出来的点）至少要有 family / name / index / tok_s / task_s / task_est_s。
    `task_s` 是官方每任务耗时（决定 y 用的面积），`task_est_s` 只参与面积编码的
    定义域 —— 与渲染面 `taskTimeOf` 的取值顺序一致（官方优先、缺失才用估计），
    否则同一份数据在爬虫侧与画面上会按两套域缩放，λ 就不再是画面误差的最小二乘。

    x = ln(锚点分数 / 本档分数)
    y = ln((本档面积 / 锚点面积) / (本档 tok/s / 锚点 tok/s))
    λ = max(0, Σxy / Σx²)，分母为 0 或无可用数据时 λ = 0（= 关闭收缩）

    λ ≥ 0 是刻意的：它只允许"分数低就缩小"，不允许反过来把低分档放大成
    看起来比高分档更大的球 —— 那是数据没支持的结论。

    面积用**面积分数**（.04–1）而不是画出来的半径平方：像素半径保留一位小数，
    那是显示层的取整；拿它进拟合会把 R_MAX 不同的两张画布算出两个 λ。
    用分数之后面积比里连 R_MAX 都约掉了，同一份数据在两面必然同一个 λ。
    """
    # 与渲染面 task_point 的取值顺序逐项对齐：官方有效正数优先，**无效或缺失**
    # 才退到派生估计。只判 `is None` 会让官方的 0 秒吞掉估计值，域就和画面不一致。
    domain_vals = []
    for r in rows:
        t = valid_task_time(r.get("task_s"))
        if t is None:
            t = valid_task_time(r.get("task_est_s"))
        if t is not None:
            domain_vals.append(t)
    dom = (min(domain_vals), max(domain_vals)) if domain_vals else None

    indices = [v for r in rows if (v := metric_number(r.get("index"))) is not None and v > 0]
    global_max_index = max(indices) if indices else 0.0

    numeric_ok = [r for r in rows
                  if metric_number(r.get("index")) is not None and r["index"] > 0
                  and valid_task_time(r.get("tok_s")) is not None
                  and valid_task_time(r.get("task_s")) is not None]
    eligible = [r for r in numeric_ok if not is_no_reasoning_tier(r.get("tier"))]
    excluded = len(numeric_ok) - len(eligible)

    def area(row: dict) -> float:
        fraction = task_area_fraction(row["task_s"], dom[0], dom[1]) if dom else None
        return fraction if fraction is not None else TASK_MIN_FRACTION

    families = sorted({r["family"] for r in eligible if r["family"]})
    terms: list[tuple[float, float]] = []
    for family in families:
        anchor = _anchor_max(eligible, family)
        anchor_area = area(anchor)
        anchor_tps = anchor["tok_s"]
        for row in eligible:
            if row["family"] != family:
                continue
            x = math.log(anchor["index"] / row["index"])
            y = math.log((area(row) / anchor_area) / (row["tok_s"] / anchor_tps))
            terms.append((x, y))

    denominator = sum(x * x for x, _ in terms)
    lam = max(0.0, sum(x * y for x, y in terms) / denominator) if denominator else 0.0

    reference = balanced_reference(rows)
    if reference:
        reference_index = reference["reference_index"]
        reference_kind = "maximin"
    else:
        # 没有三项齐全的点时退回最高分，保持旧载荷/退化输入的行为。
        reference_index = global_max_index if global_max_index > 0 else None
        reference_kind = "max"
        reference = {
            "reference_name": "",
            "reference_balance": None,
            "reference_percentiles": None,
            "reference_n": 0,
        }
    return {
        "lambda": lam,
        "global_max_index": global_max_index,
        "reference_index": reference_index,
        "reference_kind": reference_kind,
        **reference,
        "points": len(eligible),
        "families": len(families),
        "excluded_non_reasoning": excluded,
        # 公式随载荷发布：任何一面（含以后新加的）都不必再猜乘在哪一层。
        "formula": "factor = (index / reference_index) ** lambda",
    }


def reference_index(block) -> float | None:
    """参考点：新载荷用三维均衡点，旧载荷回退到最高分。"""
    if not isinstance(block, dict):
        return None
    ref = metric_number(block.get("reference_index"))
    if ref is None or ref <= 0:
        ref = metric_number(block.get("global_max_index"))
    return ref if ref is not None and ref > 0 else None


def above_reference(index, block) -> bool:
    """是否严格高于甜区：只用于独立奖励标记，不改变气泡面积。"""
    ref = reference_index(block)
    value = metric_number(index)
    return ref is not None and value is not None and value > ref


def penalty_ready(block) -> bool:
    """载荷里这块能否真的产生收缩：是字典、λ 为有限正数、参考点有效。

    旧快照没有这块、或拟合出 λ=0（没有可解释的同族规律）时都算"不可用"：
    界面据此禁用开关并明说，不拿 factor=1 冒充一次已经做过的收缩。
    """
    if not isinstance(block, dict):
        return False
    lam = metric_number(block.get("lambda"))
    ref = reference_index(block)
    return lam is not None and lam > 0 and ref is not None


def size_factor(index, block, tps_weight: float = 1.0) -> float:
    """该分数在甜区缩放里的面积倍率；TPS 权重只减少缩小，不放大。

    载荷缺这一块（改动前生成的旧快照）、λ=0、或分数无效时返回 1 ——
    旧载荷照常渲染，只是没有缩放，不因为缺字段就整页失败。
    TPS 权重是单边的：>=1，最多 1+`tps_weight_cap`；低于 1 的值按 1 处理，
    不在分数收缩之外再额外惩罚慢模型。
    """
    if not isinstance(block, dict):
        return 1.0
    lam = metric_number(block.get("lambda"))
    ref = reference_index(block)
    value = metric_number(index)
    if lam is None or ref is None or value is None or lam <= 0 or value <= 0:
        return 1.0
    cap = metric_number(block.get("tps_weight_cap"))
    cap = 0.5 if cap is None else max(0.0, cap)
    weight = metric_number(tps_weight)
    weight = 1.0 if weight is None else min(1.0 + cap, max(1.0, weight))
    return min(1.0, (value / ref) ** lam * weight)
