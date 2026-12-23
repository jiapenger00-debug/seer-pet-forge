"""Profile the exported sprite groups of a pet SWF.

Everything the planner needs to choose animation groups lives here: frame
counts, bbox ranges, in-frame travel, how much a group actually moves, and how
closely a group's silhouette matches the main character group.

`full_body` (silhouette IoU against the reference group) is what separates a
usable action group from an effect-only layer or a head close-up.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

MASK_T = 40          # alpha threshold for "real" pixels


def frames_of(d: Path) -> list[Path]:
    return sorted(d.glob("*.png"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)


def _bbox(a: np.ndarray):
    ys, xs = np.where(a > MASK_T)
    if len(xs) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _mask_norm(a: np.ndarray, size: int = 96) -> np.ndarray:
    """Binary mask of the alpha channel, cropped to bbox and resized square."""
    bb = _bbox(a)
    if bb is None:
        return np.zeros((size, size), bool)
    m = (a[bb[1]:bb[3], bb[0]:bb[2]] > MASK_T).astype(np.uint8) * 255
    im = Image.fromarray(m).resize((size, size), Image.BILINEAR)
    return np.array(im) > 127


def _iou(x: np.ndarray, y: np.ndarray) -> float:
    u = (x | y).sum()
    return float((x & y).sum() / u) if u else 0.0


@dataclass
class Group:
    name: str
    frames: int = 0
    canvas: tuple[int, int] = (0, 0)
    w: tuple[int, int] = (0, 0)
    h: tuple[int, int] = (0, 0)
    top: tuple[int, int] = (0, 0)
    cx_span: int = 0
    empty: int = 0
    median_w: int = 0
    median_h: int = 0
    motion: float = 0.0            # mean adjacent-frame visible pixel change
    jump: float = 0.0              # biggest adjacent-frame change (pose switch)
    full_body: float = 0.0         # silhouette IoU vs the reference group
    scale_ratio: float = 0.0       # median height / reference median height
    is_pet: bool = False
    usable: bool = False
    why: str = ""
    windows: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["canvas"] = list(self.canvas)
        d["w"] = list(self.w)
        d["h"] = list(self.h)
        d["top"] = list(self.top)
        # numpy silhouettes are internal scoring state, never serialised
        d["windows"] = [{k: v for k, v in w.items() if not k.startswith("_")}
                        for w in self.windows]
        return d


def _scan(d: Path) -> Group | None:
    fs = frames_of(d)
    if not fs:
        return None
    g = Group(name=d.name, frames=len(fs), is_pet=d.name.endswith("_pet"))
    ws, hs, tops, cxs = [], [], [], []
    prev = None
    diffs = []
    masks = []
    for i, f in enumerate(fs):
        try:
            a = np.array(Image.open(f).convert("RGBA"))[:, :, 3]
        except Exception:
            g.empty += 1
            continue
        if i == 0:
            g.canvas = (a.shape[1], a.shape[0])
        bb = _bbox(a)
        if bb is None:
            g.empty += 1
            prev = None
            continue
        ws.append(bb[2] - bb[0])
        hs.append(bb[3] - bb[1])
        tops.append(bb[1])
        cxs.append((bb[0] + bb[2]) // 2)
        if prev is not None and prev.shape == a.shape:
            diffs.append(float((np.abs(prev.astype(int) - a.astype(int)) > 24).mean()))
        prev = a
        if len(masks) < 12:                      # sample silhouettes, not all frames
            masks.append(_mask_norm(a))
    if not ws:
        g.why = "all frames empty"
        return g
    g.w, g.h = (min(ws), max(ws)), (min(hs), max(hs))
    g.top = (min(tops), max(tops))
    g.cx_span = max(cxs) - min(cxs)
    g.median_w = int(np.median(ws))
    g.median_h = int(np.median(hs))
    g.motion = float(np.mean(diffs)) if diffs else 0.0
    g.jump = float(np.max(diffs)) if diffs else 0.0
    g._masks = masks                              # type: ignore[attr-defined]
    return g


def _windows(g: Group, d: Path, min_len: int = 6) -> list[dict]:
    """Slide a window over the group and score candidate frame ranges.

    Scoring is driven by **pose change**, not raw pixel motion: a skill effect
    flashing behind a standing character produces a lot of pixel change while
    the character does not move at all, and picking those windows is what makes
    every state look like "idle plus a different glow".

    Each window carries `pose_change` (how far the silhouette moves inside the
    window), `stability` (bbox size steadiness) and `mask` (silhouette of the
    middle frame, kept out of the JSON on purpose).
    """
    fs = frames_of(d)
    n = len(fs)
    if n < min_len:
        return []
    arrs, masks = [], []
    for f in fs:
        try:
            a = np.array(Image.open(f).convert("RGBA"))[:, :, 3]
        except Exception:
            a = None
        arrs.append(a)
        masks.append(_mask_norm(a) if a is not None else None)
    sizes = []
    for a in arrs:
        bb = _bbox(a) if a is not None else None
        sizes.append((bb[2] - bb[0], bb[3] - bb[1]) if bb else (0, 0))
    out = []
    for length in (8, 12, 16, 24, 32):
        if length > n:
            continue
        for start in range(0, n - length + 1, max(1, length // 4)):
            seg = arrs[start:start + length]
            if any(x is None for x in seg):
                continue
            hs = [sizes[i][1] for i in range(start, start + length)]
            if min(hs) == 0:
                continue
            seg_masks = [m for m in masks[start:start + length] if m is not None]
            if len(seg_masks) < 2:
                continue
            pose_change = max(1.0 - _iou(m, seg_masks[0]) for m in seg_masks[1:])
            stability = 1.0 - min(1.0, float(np.std(hs)) / max(1.0, float(np.mean(hs))))
            # A usable loop animates without switching pose: near 0 is a still
            # image, above ~0.45 is a different pose spliced into the window.
            coherence = -abs(pose_change - 0.18)
            score = coherence + stability * 0.4
            out.append({"start": start, "stop": start + length,
                        "score": round(score, 4),
                        "pose_change": round(pose_change, 3),
                        "stability": round(stability, 3),
                        "_mask": seg_masks[len(seg_masks) // 2]})
    out.sort(key=lambda x: -x["score"])
    picked, used = [], []
    for w in out:
        if any(not (w["stop"] <= u["start"] or w["start"] >= u["stop"]) for u in used):
            continue
        picked.append(w)
        used.append(w)
        if len(picked) >= 4:
            break
    return picked


def profile(exp: Path, reference: str | None = None) -> list[Group]:
    """Profile every sprite group under `exp`, scoring against a reference group.

    The reference defaults to the `_pet` group (the main character body); when
    no group carries that suffix the largest stable group is used instead.
    """
    exp = Path(exp)
    groups = []
    for d in sorted(exp.iterdir()):
        if d.is_dir():
            g = _scan(d)
            if g:
                groups.append(g)
    if not groups:
        return []

    ref = next((g for g in groups if g.is_pet), None)
    if ref is None:
        cands = [g for g in groups if g.frames >= 12 and g.median_h > 0]
        ref = max(cands, key=lambda g: g.frames * g.median_h) if cands else groups[0]
    ref_masks = getattr(ref, "_masks", [])
    ref_mask = ref_masks[len(ref_masks) // 2] if ref_masks else None

    for g in groups:
        masks = getattr(g, "_masks", [])
        if ref_mask is not None and masks:
            g.full_body = round(max(_iou(m, ref_mask) for m in masks), 3)
        if ref.median_h:
            g.scale_ratio = round(g.median_h / ref.median_h, 3)
        g.usable, g.why = _judge(g, ref)
        if g.usable and g.frames >= 8:
            g.windows = _windows(g, exp / g.name)
    return groups


def _judge(g: Group, ref: Group) -> tuple[bool, str]:
    if g.frames < 6:
        return False, f"只有 {g.frames} 帧（不够 6 帧循环）"
    if g.median_h <= 0:
        return False, "全空帧"
    if g is ref:
        return True, "主角组（参考基准）"
    if g.full_body < 0.35:
        return False, f"轮廓与主角组差太多（IoU {g.full_body:.2f}），多半是特效层或局部特写"
    if g.scale_ratio > 2.4:
        return False, f"比主角大 {g.scale_ratio:.1f} 倍，是特写镜头"
    if g.scale_ratio < 0.35:
        return False, f"只有主角的 {g.scale_ratio:.0%}，是零件"
    if g.motion < 0.002:
        return False, "几乎不动（静止帧）"
    return True, f"可用（IoU {g.full_body:.2f}，比例 {g.scale_ratio:.2f}，动 {g.motion:.3f}）"


def contact_sheet(exp: Path, out: Path, groups: list[Group],
                  thumb_h: int = 84, max_cols: int = 22) -> Path:
    """Filmstrip of every group so a human can pick windows by eye."""
    exp, out = Path(exp), Path(out)
    rows = []
    for g in groups:
        fs = frames_of(exp / g.name)
        if not fs:
            continue
        step = max(1, len(fs) // max_cols)
        sel = fs[::step][:max_cols]
        thumbs = []
        for p in sel:
            im = Image.open(p).convert("RGBA")
            bb = im.getbbox()
            if bb:
                im = im.crop(bb)
            r = thumb_h / max(1, im.height)
            im = im.resize((max(1, round(im.width * r)), thumb_h), Image.LANCZOS)
            thumbs.append((p.stem, im))
        rows.append((g, len(fs), step, thumbs))
    if not rows:
        raise RuntimeError(f"{exp} 下没有可渲染的组")
    cell = thumb_h + 26
    width = max(sum(t.width + 4 for _, t in r[3]) for r in rows) + 8
    height = len(rows) * (cell + 8) + 8
    sheet = Image.new("RGB", (width, height), (26, 28, 34))
    d = ImageDraw.Draw(sheet)
    y = 4
    for g, total, step, thumbs in rows:
        tag = "✓" if g.usable else "✗"
        d.text((4, y), f"{tag} {g.name}  ({total} 帧, 画布 {g.canvas[0]}x{g.canvas[1]}, "
                       f"每 {step} 帧取 1)  IoU={g.full_body:.2f}  {g.why}",
               fill=(150, 230, 160) if g.usable else (200, 150, 150))
        x = 4
        for idx, im in thumbs:
            sheet.paste(im, (x, y + 16), im)
            d.text((x + 1, y + 17 + thumb_h), idx, fill=(150, 170, 200))
            x += im.width + 4
        y += cell + 8
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return out
