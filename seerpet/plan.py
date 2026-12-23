"""Turn group profiles into a plan.json (which group + frame window per state).

The plan is plain data — the UI and the CLI both edit the same file, and the
extractor reads nothing else. Auto-picking is a heuristic: it gets the common
cases right and every choice is overridable, because no rule can tell a
"head close-up" from a "body action" with certainty on art this varied.
"""
from __future__ import annotations

import json
from pathlib import Path

from .analyze import Group
from .config import PLAN_STATES

# states that need real motion first; the calmer ones can fall back to idle
PRIORITY = ["running", "waving", "waiting", "review", "failed"]


def _best_window(g: Group, taken: list[tuple[int, int]]) -> dict | None:
    for w in g.windows:
        if all(w["stop"] <= s or w["start"] >= e for s, e in taken):
            return w
    return g.windows[0] if g.windows else None


def _dist_to(mask, ref_mask) -> float:
    """1 - IoU between two normalised silhouettes (0 = same pose)."""
    if mask is None or ref_mask is None:
        return 0.0
    u = (mask | ref_mask).sum()
    return 1.0 - float((mask & ref_mask).sum() / u) if u else 0.0


def auto_plan(groups: list[Group], pid: int) -> dict:
    """Pick a group + window for each of the six source states.

    `idle` is the calmest window of the reference (main character) group.
    Every other state then takes the window whose silhouette is **furthest from
    idle** — that is what makes the states visibly different instead of six
    copies of the idle pose under different glows.
    """
    ref = next((g for g in groups if g.is_pet), None)
    if ref is None:
        usable = [g for g in groups if g.usable]
        ref = max(usable, key=lambda g: g.frames * g.median_h) if usable else None
    if ref is None:
        raise RuntimeError("没有任何可用的动画组，无法生成方案")

    plan: dict[str, list] = {}
    taken: dict[str, list[tuple[int, int]]] = {}

    # idle: the calmest window that still animates a little
    animated = [w for w in ref.windows if w.get("pose_change", 0) >= 0.01]
    idle_candidates = sorted(animated or ref.windows, key=lambda w: w.get("pose_change", 1.0))
    idle_win = idle_candidates[0] if idle_candidates else {
        "start": 0, "stop": min(ref.frames, 24), "_mask": None}
    idle_mask = idle_win.get("_mask")
    plan["idle"] = [ref.name, idle_win["start"], idle_win["stop"]]
    taken[ref.name] = [(idle_win["start"], idle_win["stop"])]

    # every candidate window in every usable group, ranked by distance from idle
    # minus a penalty for marginal groups: a group that only barely matches the
    # character (low IoU) or draws it at a different zoom (scale_ratio far from
    # 1) produces a row that looks like a part or a close-up, not a state.
    import math

    def _penalty(g: Group) -> float:
        p = 0.8 * (1.0 - g.full_body)
        if g.scale_ratio > 0:
            p += 0.5 * abs(math.log(g.scale_ratio))
        return p

    cands = []
    for g in groups:
        if not g.usable:
            continue
        for w in g.windows:
            if g is ref and w is idle_win:
                continue
            if any(not (w["stop"] <= s or w["start"] >= e) for s, e in taken.get(g.name, [])):
                continue
            cands.append((g, w, _dist_to(w.get("_mask"), idle_mask) - _penalty(g)))
    cands.sort(key=lambda t: -t[2])

    for state in PRIORITY:
        pick = None
        for g, w, dist in cands:
            if any(not (w["stop"] <= s or w["start"] >= e)
                   for s, e in taken.get(g.name, [])):
                continue
            pick = (g, w)
            break
        if pick is None:                       # nothing left: reuse idle frames
            g, w = ref, idle_win
        else:
            g, w = pick
        plan[state] = [g.name, w["start"], w["stop"]]
        taken.setdefault(g.name, []).append((w["start"], w["stop"]))

    return {k: plan[k] for k in PLAN_STATES if k in plan}


def explain(plan: dict, groups: list[Group]) -> list[str]:
    by_name = {g.name: g for g in groups}
    lines = []
    for state in PLAN_STATES:
        if state not in plan:
            lines.append(f"{state:8s} ✗ 方案里没有这个状态")
            continue
        name, start, stop = plan[state]
        g = by_name.get(name)
        if g is None:
            lines.append(f"{state:8s} ✗ 组 {name} 不存在")
            continue
        lines.append(f"{state:8s} {name}[{start}:{stop}] "
                     f"({stop - start} 帧 / 组共 {g.frames}) IoU={g.full_body:.2f} {g.why}")
    return lines


def validate(plan: dict, exp: Path) -> list[str]:
    """Structural problems that would make extraction fail or produce junk."""
    problems = []
    names = {d.name for d in Path(exp).iterdir() if d.is_dir()}
    for state in PLAN_STATES:
        if state not in plan:
            problems.append(f"缺少状态 {state}")
            continue
        entry = plan[state]
        if not isinstance(entry, list) or len(entry) != 3:
            problems.append(f"{state}: 格式应为 [组名, 起, 止]")
            continue
        name, start, stop = entry
        if name not in names:
            problems.append(f"{state}: 组 {name} 不存在")
            continue
        n = len(list((Path(exp) / name).glob("*.png")))
        if not isinstance(start, int) or not isinstance(stop, int):
            problems.append(f"{state}: 起止帧必须是整数")
        elif not (0 <= start < stop <= n):
            problems.append(f"{state}: 帧窗口 [{start}:{stop}] 超出范围（共 {n} 帧）")
        elif stop - start < 6:
            problems.append(f"{state}: 窗口只有 {stop - start} 帧，不足 6 帧循环")
    return problems


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(plan: dict, path: Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
