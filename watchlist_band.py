#!/usr/bin/env python3
"""按 Pareto 条带与 TTL 回放 watchlist 进出，供两阶段评估。

Stage 1：只按 Pareto 距离条带保留，不启用任何状态。
Stage 2：在条带/核心/TTL/Pareto 豁免上回放，观察连续性与抖动。

条带阈值取 OpenAI Sol 与 Anthropic Sonnet 两条代际线里最宽的同档
Pareto 距离差；今天该值是 0.2135。
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
import json
import sqlite3

import fetch_model_data as F
import mr_paths

CORE_FLOOR = 50
TRIAL_TTL_DAYS = 30
PARETO_GRACE_DAYS = 180


@dataclass
class Day:
    day: date
    models: list[dict]
    ranks: list[int]
    vendors: dict[str, dict]
    threshold: float
    pairs: list[dict]
    core_line: int

    @property
    def label(self) -> str:
        return self.day.isoformat()


@dataclass
class VendorState:
    last_core: date | None = None
    last_band: date | None = None
    last_pareto: date | None = None
    ever_pareto: bool = False
    ever_core: bool = False
    legacy: bool = False


@dataclass
class Replay:
    stage1: list[dict] = field(default_factory=list)
    stage2: list[dict] = field(default_factory=list)
    last: Day | None = None
    final_state: dict[str, VendorState] = field(default_factory=dict)


def load_days(db_path=mr_paths.DB_PATH) -> list[tuple[str, list[dict]]]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    raw = con.execute(
        "SELECT ts,payload FROM snapshots WHERE source='aa' AND ok=1 ORDER BY ts"
    ).fetchall()
    by_day: dict[str, list[dict]] = {}
    for ts, payload in raw:
        by_day[ts[:10]] = json.loads(payload)
    return sorted(by_day.items())


def _prepare(raw: list[dict], label: str) -> Day:
    models = [dict(m) for m in F.plotted_models(raw)]
    F.annotate_efficiency(models)
    ranks = F.competition_ranks(models)
    return Day(
        day=date.fromisoformat(label),
        models=models,
        ranks=ranks,
        vendors={},
        threshold=0.0,
        pairs=[],
        core_line=CORE_FLOOR,
    )


def _tier(name: str) -> str:
    return F.split_series(name)[1]


def band_threshold(models: list[dict]) -> tuple[float, list[dict]]:
    """Sol/Sonnet 两条代际线里最宽的同档 Pareto 距离差。"""
    sol: dict[str, list[dict]] = defaultdict(list)
    son: dict[str, list[dict]] = defaultdict(list)
    for m in models:
        dist = m.get("dist_front")
        if dist is None:
            continue
        name = str(m.get("name") or "").lower()
        if m.get("creator") == "OpenAI" and "sol" in name:
            sol[_tier(name)].append(m)
        elif m.get("creator") == "Anthropic" and "sonnet" in name:
            son[_tier(name)].append(m)

    pairs = []
    for tier in sorted(set(sol) & set(son)):
        a = min(sol[tier], key=lambda m: m["dist_front"])
        b = min(son[tier], key=lambda m: m["dist_front"])
        pairs.append({
            "tier": tier,
            "sol": a["name"], "sol_dist": round(a["dist_front"], 4),
            "sonnet": b["name"], "sonnet_dist": round(b["dist_front"], 4),
            "gap": round(abs(a["dist_front"] - b["dist_front"]), 4),
        })
    if pairs:
        return max(p["gap"] for p in pairs), pairs

    # 没有任何同档配对时，用两条线的最宽差兜底；日志在 evaluate 里说明。
    sol_d = [m["dist_front"] for tier in sol.values() for m in tier]
    son_d = [m["dist_front"] for tier in son.values() for m in tier]
    if sol_d and son_d:
        return round(max(abs(a - b) for a in sol_d for b in son_d), 4), []
    return 0.0, []


def _vendor_metrics(day: Day) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i, m in enumerate(day.models):
        creator = m.get("creator") or ""
        if not creator:
            continue
        v = out.setdefault(creator, {
            "best_rank": None, "min_dist": None, "on_frontier": False,
            "models": 0, "names": [],
        })
        rank = day.ranks[i]
        if v["best_rank"] is None or rank < v["best_rank"]:
            v["best_rank"] = rank
        dist = m.get("dist_front")
        if dist is not None and (v["min_dist"] is None or dist < v["min_dist"]):
            v["min_dist"] = dist
        if m.get("on_frontier"):
            v["on_frontier"] = True
        v["models"] += 1
        v["names"].append(m.get("name"))
    return out


def _band_models(day: Day) -> tuple[list[dict], list[str]]:
    models = [
        m for m in day.models
        if m.get("dist_front") is not None
        and m["dist_front"] <= day.threshold
    ]
    return models, sorted({m.get("creator") for m in models if m.get("creator")})


def _line_cover(trial: dict[str, dict], core_line: int, today: date) -> tuple[dict[str, dict], int]:
    """按档尾 TTL 覆盖：线内成员即使自身过期也保留，线尾全过期才上移。"""
    active = dict(trial)
    while active:
        line = max([core_line] + [v["best_rank"] for v in active.values()])
        group = [name for name, v in active.items() if v["best_rank"] == line]
        valid = [name for name in group if active[name]["expires"] > today]
        if valid:
            for name in group:
                if active[name]["expires"] <= today:
                    del active[name]
            return active, line
        for name in group:
            del active[name]
    return active, core_line


def replay(days: list[tuple[str, list[dict]]], seed: dict[str, date] | None = None) -> Replay:
    state: dict[str, VendorState] = {}
    for name, day in (seed or {}).items():
        state[name] = VendorState(last_band=day, legacy=True)
    out = Replay()

    for label, raw in days:
        day = _prepare(raw, label)
        day.vendors = _vendor_metrics(day)
        day.threshold, day.pairs = band_threshold(day.models)
        deepseek = day.vendors.get("DeepSeek", {}).get("best_rank")
        day.core_line = max(CORE_FLOOR, deepseek or CORE_FLOOR)

        for name, v in day.vendors.items():
            st = state.setdefault(name, VendorState())
            if v["best_rank"] is not None and v["best_rank"] <= day.core_line:
                st.last_core = day.day
                st.ever_core = True
            if v["min_dist"] is not None and v["min_dist"] <= day.threshold:
                st.last_band = day.day
            if v["on_frontier"] or (
                v["min_dist"] is not None and v["min_dist"] <= day.threshold
            ):
                st.last_pareto = day.day
            if v["on_frontier"]:
                st.ever_pareto = True

        band_models, band_vendors = _band_models(day)
        out.stage1.append({
            "day": day.label, "threshold": day.threshold,
            "models": len(band_models), "vendors": len(band_vendors),
            "vendor_set": band_vendors,
        })

        core = {n for n, v in day.vendors.items()
                if v["best_rank"] is not None and v["best_rank"] <= day.core_line}
        near = set()
        grace = set()
        trial: dict[str, dict] = {}
        for name, v in day.vendors.items():
            st = state[name]
            if name in core:
                continue
            if st.ever_pareto and v["min_dist"] is not None and v["min_dist"] <= day.threshold:
                near.add(name)
                continue
            if st.ever_pareto and st.last_pareto:
                until = st.last_pareto + timedelta(days=PARETO_GRACE_DAYS)
                if until >= day.day:
                    grace.add(name)
                    continue
            last = st.last_core or st.last_band
            if last is None:
                continue
            expires = last + timedelta(days=TRIAL_TTL_DAYS)
            if expires < day.day:
                continue
            trial[name] = {
                "best_rank": v["best_rank"], "expires": expires,
                "line": st.ever_core or st.legacy,
            }

        line_trial = {n: v for n, v in trial.items() if v["line"]}
        band_trial = {n: v for n, v in trial.items() if not v["line"]}
        line_trial, line = _line_cover(line_trial, day.core_line, day.day)
        band_trial = {n: v for n, v in band_trial.items() if v["expires"] > day.day}
        active = core | near | grace | set(line_trial) | set(band_trial)
        out.stage2.append({
            "day": day.label, "core": len(core), "near": len(near),
            "grace": len(grace), "trial": len(line_trial) + len(band_trial),
            "line_trial": len(line_trial), "band_trial": len(band_trial),
            "line": line, "active": sorted(active), "active_n": len(active),
            "trial_detail": sorted(
                [{"name": n, **v} for n, v in {**line_trial, **band_trial}.items()],
                key=lambda x: (-x["best_rank"], x["name"]),
            ),
        })
        out.last = day

    out.final_state = state
    return out


def _summary(rows: list[dict], key: str) -> dict:
    counts = [r[key] for r in rows]
    changes = sum(
        1 for a, b in zip(rows, rows[1:]) if a.get("vendor_set") != b.get("vendor_set")
    )
    return {
        "days": len(rows),
        "min": min(counts) if counts else 0,
        "max": max(counts) if counts else 0,
        "avg": round(sum(counts) / len(counts), 1) if counts else 0,
        "changes": changes,
        "last": rows[-1] if rows else None,
    }


def evaluate(days: list[tuple[str, list[dict]]], seed: dict[str, date] | None = None) -> dict:
    rep = replay(days, seed)
    # 给 churn 统计补上集合字段；Stage 1 已在 replay 里放好。
    for r in rep.stage2:
        r["vendor_set"] = tuple(r["active"])
    last = rep.last
    if last is None:
        return {"days": 0}
    band_models, band_vendors = _band_models(last)
    return {
        "last_day": last.label,
        "threshold": last.threshold,
        "pairs": last.pairs,
        "core_line": last.core_line,
        "stage1": {
            "models": len(band_models),
            "vendors": band_vendors,
            "summary": _summary(rep.stage1, "vendors"),
        },
        "stage2": {
            **{k: v for k, v in rep.stage2[-1].items() if k != "active"},
            "vendors": rep.stage2[-1]["active"],
            "summary": _summary(rep.stage2, "active_n"),
        },
        "timeline": rep.stage2,
    }


def current_seed(days: list[tuple[str, list[dict]]]) -> dict[str, date]:
    """把当前 watchlist 厂商按首次出现日种进 replay，模拟迁移而不是从空白开始。"""
    words = F.load_config().get("keyword_include") or []
    if not days or not words:
        return {}
    first: dict[str, date] = {}
    for label, raw in days:
        d = date.fromisoformat(label)
        for row in F.plotted_models(raw):
            creator = row.get("creator") or ""
            if creator and creator not in first and F.want_row(row, words, []):
                first[creator] = d
    return first


def _latest_models() -> list[dict]:
    text = mr_paths.LATEST_JS.read_text(encoding="utf-8")
    payload = json.loads(text.split("=", 1)[1].strip().rstrip(";"))
    return F.plotted_models(payload.get("models") or [])


def latest_report(rep: Replay, seed: dict[str, date] | None = None,
                  rank_by: dict[tuple[str, str], int] | None = None) -> dict:
    """生产口径：用 latest.js 的模型域再算一次今天的状态。"""
    models = [dict(m) for m in _latest_models()]
    if not models:
        return {}
    day = _prepare(models, date.today().isoformat())
    if rank_by:
        day.ranks = [rank_by.get((m.get("name"), m.get("creator")), 10**6)
                     for m in day.models]
    day.vendors = _vendor_metrics(day)
    day.threshold, day.pairs = band_threshold(day.models)
    deepseek = day.vendors.get("DeepSeek", {}).get("best_rank")
    day.core_line = max(CORE_FLOOR, deepseek or CORE_FLOOR)
    state = dict(rep.final_state)
    for name, d in (seed or {}).items():
        state.setdefault(name, VendorState(last_band=d, legacy=True))
    for name, v in day.vendors.items():
        st = state.setdefault(name, VendorState())
        if v["best_rank"] is not None and v["best_rank"] <= day.core_line:
            st.last_core = day.day
            st.ever_core = True
        if v["min_dist"] is not None and v["min_dist"] <= day.threshold:
            st.last_band = day.day
        if v["on_frontier"] or (
            v["min_dist"] is not None and v["min_dist"] <= day.threshold
        ):
            st.last_pareto = day.day
        if v["on_frontier"]:
            st.ever_pareto = True
    core = {n for n, v in day.vendors.items()
            if v["best_rank"] is not None and v["best_rank"] <= day.core_line}
    near, grace, trial = set(), set(), {}
    for name, v in day.vendors.items():
        st = state[name]
        if name in core:
            continue
        if st.ever_pareto and v["min_dist"] is not None and v["min_dist"] <= day.threshold:
            near.add(name)
            continue
        if st.ever_pareto and st.last_pareto:
            until = st.last_pareto + timedelta(days=PARETO_GRACE_DAYS)
            if until >= day.day:
                grace.add(name)
                continue
        last = st.last_core or st.last_band
        if last is None:
            continue
        expires = last + timedelta(days=TRIAL_TTL_DAYS)
        if expires < day.day:
            continue
        trial[name] = {
            "best_rank": v["best_rank"], "expires": expires,
            "line": st.ever_core or st.legacy,
        }
    line_trial = {n: v for n, v in trial.items() if v["line"]}
    band_trial = {n: v for n, v in trial.items() if not v["line"]}
    line_trial, line = _line_cover(line_trial, day.core_line, day.day)
    band_trial = {n: v for n, v in band_trial.items() if v["expires"] > day.day}
    band_models, band_vendors = _band_models(day)
    return {
        "threshold": day.threshold, "pairs": day.pairs, "core_line": day.core_line,
        "core": len(core), "near": len(near), "grace": len(grace),
        "trial": len(line_trial) + len(band_trial),
        "line_trial": len(line_trial), "band_trial": len(band_trial),
        "line": line,
        "stage1_models": len(band_models), "stage1_vendors": band_vendors,
        "active": sorted(core | near | grace | set(line_trial) | set(band_trial)),
        "trial_detail": sorted(
            [{"name": n, **v} for n, v in {**line_trial, **band_trial}.items()],
            key=lambda x: (-x["best_rank"], x["name"]),
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(mr_paths.DB_PATH))
    ap.add_argument("--json", action="store_true", help="输出完整 JSON")
    ap.add_argument("--seed-current", action="store_true",
                    help="用当前 watchlist 作为迁移种子")
    args = ap.parse_args()
    days = load_days(args.db)
    seed = current_seed(days) if args.seed_current else None
    result = evaluate(days, seed)
    rep = replay(days, seed)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    print(f"last={result['last_day']} threshold={result['threshold']:.4f} "
          f"core_line=#{result['core_line']}")
    for p in result["pairs"]:
        print(f"  {p['tier']:<6} Sol {p['sol_dist']:.4f} / "
              f"Sonnet {p['sonnet_dist']:.4f} -> {p['gap']:.4f}")
    s1, s2 = result["stage1"], result["stage2"]
    print(f"\nStage 1  {s1['models']} models / {len(s1['vendors'])} vendors")
    print("  " + "、".join(s1["vendors"]))
    print(f"\nStage 2  core={s2['core']} near={s2['near']} grace={s2['grace']} "
          f"trial={s2['trial']} line=#{s2['line']} active={s2['active_n']}")
    print("  " + "、".join(s2["vendors"]))
    last_label, last_raw = days[-1]
    raw_day = _prepare([dict(m) for m in last_raw], last_label)
    rank_by = {(m.get("name"), m.get("creator")): raw_day.ranks[i]
               for i, m in enumerate(raw_day.models)}
    latest = latest_report(rep, seed, rank_by)
    if latest:
        print(f"\nlatest.js  阈值 {latest['threshold']:.4f} "
              f"Stage1 {latest['stage1_models']} 模型 / "
              f"{len(latest['stage1_vendors'])} 家")
        print("  " + "、".join(latest["stage1_vendors"]))
        print(f"  Stage2 core=#{latest['core_line']} near={latest['near']} "
              f"trial={latest['trial']} line=#{latest['line']} "
              f"active={len(latest['active'])}")
        print("  " + "、".join(latest["active"]))
        for t in latest.get("trial_detail") or []:
            print(f"    trial {t['name']:<20} #{t['best_rank']:<4} "
                  f"expires={t['expires']} line={t['line']}")
    print("\n52 天回放")
    print(f"  Stage 1  厂商数 {s1['summary']['min']}-{s1['summary']['max']} "
          f"均值 {s1['summary']['avg']} 变更 {s1['summary']['changes']} 次")
    print(f"  Stage 2  厂商数 {s2['summary']['min']}-{s2['summary']['max']} "
          f"均值 {s2['summary']['avg']} 变更 {s2['summary']['changes']} 次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
