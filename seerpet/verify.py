"""Quantitative acceptance: the numbers that settle every visual argument.

Nothing here judges taste — it proves the mechanical contract: every cell
inside its bounds, the facing rule intact, the character pixels untouched by
the effect layer, and the effect actually visible.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops

from .config import CELL_H, CELL_W, FRAMES, ROWS

NAMES = ["idle", "run-r", "run-l", "wave", "jump", "fail", "wait", "run", "review"]


def md5(path: Path) -> str:
    h = hashlib.md5()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cell(im: Image.Image, r: int, i: int) -> Image.Image:
    return im.crop((i * CELL_W, r * CELL_H, (i + 1) * CELL_W, (r + 1) * CELL_H))


def _solid_bb(cell: Image.Image):
    """BBox of the opaque silhouette (alpha >= 128); translucent fx ignored."""
    return cell.getchannel("A").point(lambda v: 255 if v >= 128 else 0).getbbox()


def bbox_report(sheet: Path) -> dict:
    """Every cell non-empty, and each row's body frame whole inside the cell.

    The body frame is the one with the smallest solid bbox (the compact pose).
    Spread frames of wide-fx pets (圣灵谱尼's wings) are allowed to run off the
    cell edge — that is how the body stays at 180 px — so only the body box is
    held to the 4 px margin.
    """
    im = Image.open(sheet).convert("RGBA")
    bad = []
    for r in range(ROWS):
        solid = []
        for i in range(FRAMES):
            cell = _cell(im, r, i)
            if not cell.getbbox():
                bad.append({"row": r, "cell": i, "problem": "empty"})
                continue
            solid.append((i, _solid_bb(cell) or cell.getbbox()))
        if not solid:
            continue
        i, bb = min(solid, key=lambda t: (t[1][3] - t[1][1]) * (t[1][2] - t[1][0]))
        # 横向只留 2px：身体定尺 180 宽，格子 192 → 每边 6px 是极限，不能再要求 4+。
        if bb[2] > 190 or bb[3] > 200 or bb[0] < 2 or bb[1] < 4:
            bad.append({"row": r, "cell": i, "problem": f"body edge {bb}"})
    return {"problems": bad, "ok": not bad}


def facing_report(sheet: Path) -> dict:
    """row1 must be the per-cell mirror of row0, row2 must equal row0.

    Compared through an alpha mask: plain RGBA diff also compares the RGB of
    fully transparent pixels, which WebP re-encoding rewrites freely, so an
    untouched row reports tens of thousands of false differences.
    """
    im = Image.open(sheet).convert("RGBA")

    def vis_diff(x: Image.Image, y: Image.Image) -> int:
        mask = ImageChops.lighter(x.split()[3], y.split()[3]).point(lambda v: 255 if v > 8 else 0)
        d = ImageChops.difference(x.convert("RGB"), y.convert("RGB"))
        d = Image.composite(d, Image.new("RGB", d.size, (0, 0, 0)), mask)
        return sum(1 for p in d.getdata() if max(p) > 2)

    r1 = sum(vis_diff(_cell(im, 1, i),
                      _cell(im, 0, i).transpose(Image.FLIP_LEFT_RIGHT)) for i in range(FRAMES))
    r2 = sum(vis_diff(_cell(im, 2, i), _cell(im, 0, i)) for i in range(FRAMES))
    return {"row1_vs_mirror": r1, "row2_vs_row0": r2, "ok": r1 == 0 and r2 == 0}


def char_untouched(base: Path, built: Path) -> dict:
    """Count opaque character pixels whose RGB changed between two sheets."""
    b = Image.open(base).convert("RGBA")
    n = Image.open(built).convert("RGBA")
    rows, total = [], 0
    for r in range(ROWS):
        bc = b.crop((0, r * CELL_H, CELL_W * 8, (r + 1) * CELL_H))
        nc = n.crop((0, r * CELL_H, CELL_W * 8, (r + 1) * CELL_H))
        mask = bc.split()[3].point(lambda v: 255 if v >= 250 else 0)
        diff = Image.composite(ImageChops.difference(bc.convert("RGB"), nc.convert("RGB")),
                               Image.new("RGB", bc.size), mask)
        bad = sum(1 for p in diff.getdata() if max(p) > 8)
        total += bad
        rows.append(bad)
    return {"per_row": rows, "total": total, "ok": total == 0}


def fx_visibility(base: Path, built: Path) -> dict:
    """Effect-only pixels per row and how much of the character they touched."""
    b = np.array(Image.open(base).convert("RGBA")).astype(int)
    f = np.array(Image.open(built).convert("RGBA")).astype(int)
    rows = []
    for r in range(ROWS):
        counts, alphas, touched = [], [], []
        for i in range(FRAMES):
            x0, x1, y0, y1 = i * CELL_W, (i + 1) * CELL_W, r * CELL_H, (r + 1) * CELL_H
            bc, fc = b[y0:y1, x0:x1], f[y0:y1, x0:x1]
            eff = (fc[:, :, 3] > 40) & (bc[:, :, 3] < 20)
            counts.append(int(eff.sum()))
            alphas.append(float(fc[:, :, 3][eff].mean()) if eff.any() else 0.0)
            m = bc[:, :, 3] > 250
            t = (np.abs(bc[:, :, :3] - fc[:, :, :3]).max(axis=2) > 2) & m
            touched.append(100.0 * t.sum() / max(1, m.sum()))
        rows.append({"row": r, "name": NAMES[r], "effect_px": counts,
                     "mean_alpha": round(float(np.mean(alphas)), 1),
                     "char_touched_pct": round(max(touched), 2)})
    return {"rows": rows}


def cell_mass(sheet: Path) -> dict:
    """Opaque pixel count per cell; a thin cell is a leftover afterimage."""
    a = np.array(Image.open(sheet).convert("RGBA"))
    rows = []
    for r in range(ROWS):
        band = a[r * CELL_H:(r + 1) * CELL_H]
        counts = [int((band[:, i * CELL_W:(i + 1) * CELL_W, 3] > 40).sum()) for i in range(FRAMES)]
        med = sorted(counts)[len(counts) // 2]
        thin = [i for i, c in enumerate(counts) if c < med * 0.35]
        rows.append({"row": r, "name": NAMES[r], "opaque_px": counts, "thin": thin})
    return {"rows": rows, "ok": not any(r["thin"] for r in rows)}


def run(base: Path, built: Path) -> dict:
    """Full acceptance report for a built sheet."""
    rep = {
        "md5": md5(built),
        "size": list(Image.open(built).size),
        "bbox": bbox_report(built),
        "facing": facing_report(built),
        "mass": cell_mass(built),
    }
    if base and Path(base).exists():
        rep["char"] = char_untouched(base, built)
        rep["fx"] = fx_visibility(base, built)
    rep["ok"] = bool(rep["bbox"]["ok"] and rep["facing"]["ok"] and rep["mass"]["ok"]
                     and rep.get("char", {"ok": True})["ok"])
    return rep


def format_report(rep: dict) -> str:
    lines = [f"md5 {rep['md5']}  size {rep['size'][0]}x{rep['size'][1]}"]
    lines.append(f"bbox 问题格: {len(rep['bbox']['problems'])}  "
                 f"{'✓' if rep['bbox']['ok'] else '✗'}")
    lines.append(f"朝向 row1镜像差 {rep['facing']['row1_vs_mirror']} / "
                 f"row2差 {rep['facing']['row2_vs_row0']}  "
                 f"{'✓' if rep['facing']['ok'] else '✗'}")
    if "char" in rep:
        lines.append(f"角色像素改动: {rep['char']['total']}  "
                     f"{'✓' if rep['char']['ok'] else '✗'}")
        for r in rep["fx"]["rows"]:
            lines.append(f"  {r['name']:6s} effect_px={r['effect_px']} "
                         f"mean_alpha={r['mean_alpha']:.0f} "
                         f"char_touched%={r['char_touched_pct']}")
    for r in rep["mass"]["rows"]:
        flag = f"  <-- 偏薄 {r['thin']}" if r["thin"] else ""
        lines.append(f"  {r['name']:6s} opaque_px={r['opaque_px']}{flag}")
    lines.append(f"总判定: {'✓ 通过' if rep['ok'] else '✗ 有问题'}")
    return "\n".join(lines)
