"""Compose the 9-row atlas from extracted frames.

Two rules carry the whole design:

* **per-row height normalisation** — every row is scaled so the tallest frame of
  that row reaches the same target height. A single global scale breaks pets
  whose action groups are drawn at a bigger zoom than the idle group (947
  超级果然多 needed this).
* **facing rule** — row1 is the per-cell mirror of row0, row2 equals row0. It is
  re-applied on the finished cells, because mirroring a whole strip would also
  reverse the frame order.
"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from .config import (CELL_H, CELL_W, COLS, FRAMES, LIMIT_H, LIMIT_W, ROWS, STATES)

# 全精灵统一尺寸：身体实心轮廓（alpha >= SOLID_ALPHA）高 180px，宽最多 180px。
# 用「最收敛的那一帧」的实心轮廓当身体：展开帧的光翼/光束比身体大 1.6 倍
# （圣灵谱尼 1363×1213 vs 身体 947×920），按整帧包围盒缩放会把身体压到 118px；
# 现在反过来——身体定死 180px，展开帧超出格子的光翼裁掉。
BODY_H = 180
BODY_MAX_W = 180

# bottom-anchored hop curve: (vertical squash, lift in px)
JUMP_CURVE = [(1.00, 0), (0.96, 2), (1.00, -18), (1.00, -24), (1.00, -10), (0.96, 2)]
JUMP_BOTTOM = 200


def _load_seq(folder: Path, flip: bool) -> list[Image.Image]:
    files = sorted(folder.glob("*.png"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
    frames = []
    for f in files:
        with Image.open(f) as im:
            fr = im.convert("RGBA")
        if flip:
            fr = fr.transpose(Image.FLIP_LEFT_RIGHT)
        frames.append(fr)
    return frames


def pick(frames: list[Image.Image], n: int = FRAMES) -> list[Image.Image]:
    """Evenly sample n frames; a short clip is padded with its last frame."""
    if not frames:
        return []
    if len(frames) <= n:
        return frames + [frames[-1]] * (n - len(frames))
    step = (len(frames) - 1) / (n - 1)
    return [frames[round(i * step)] for i in range(n)]


SOLID_ALPHA = 128   # 不透明线以上算「身体」；半透明光焰不参与定尺寸


def _solid_bbox(frame: Image.Image):
    """BBox of the opaque pixels (alpha >= SOLID_ALPHA), None if there are none."""
    return frame.getchannel("A").point(lambda v: 255 if v >= SOLID_ALPHA else 0).getbbox()


def _row_solid(frames: list[Image.Image]):
    return [b for b in (_solid_bbox(f) for f in frames) if b]


def _body_box(frames: list[Image.Image]):
    """Solid bbox of the compact pose — the slimmest frame whose silhouette still
    covers a decent area (stray sparkle frames ignored)."""
    rows = []
    for f in frames:
        bb = _solid_bbox(f)
        if bb:
            rows.append((bb, (bb[2] - bb[0]) * (bb[3] - bb[1])))
    if not rows:
        return None
    max_a = max(a for _, a in rows)
    cand = [bb for bb, a in rows if a >= 0.3 * max_a] or [bb for bb, _ in rows]
    return min(cand, key=lambda b: b[3] - b[1])


def _row_frames(seqs: dict, state: str) -> list[Image.Image]:
    if state in seqs:
        return pick(seqs[state])
    if state == "running-right":
        return [f.transpose(Image.FLIP_LEFT_RIGHT) for f in pick(seqs["idle"])]
    return pick(seqs["idle"])


def build(frames_root: Path, outdir: Path, pet_id: str, display_name: str,
          desc: str = "", flip: bool = True, jump_scale: float = 0.85) -> Path:
    frames_root, outdir = Path(frames_root), Path(outdir)
    seqs = {}
    for d in sorted(frames_root.iterdir()):
        if d.is_dir():
            s = _load_seq(d, flip)
            if s:
                seqs[d.name] = s
    if "idle" not in seqs:
        raise RuntimeError(f"{frames_root} 下没有 idle/ 帧目录")

    idle = pick(seqs["idle"])
    sheet = Image.new("RGBA", (CELL_W * COLS, CELL_H * ROWS), (0, 0, 0, 0))
    report = {}
    for row, state in enumerate(STATES):
        frames = _row_frames(seqs, state)
        bbs = _row_solid(frames) or [b for b in (f.getbbox() for f in frames) if b]
        if not bbs:
            continue
        body = _body_box(frames)
        if body:
            bh, bw = body[3] - body[1], body[2] - body[0]
            cx, cy = (body[0] + body[2]) / 2, (body[1] + body[3]) / 2
        else:
            body = (min(b[0] for b in bbs), min(b[1] for b in bbs),
                    max(b[2] for b in bbs), max(b[3] for b in bbs))
            bh, bw = body[3] - body[1], body[2] - body[0]
            cx, cy = (body[0] + body[2]) / 2, (body[1] + body[3]) / 2
        scale = min(BODY_H / max(1, bh), BODY_MAX_W / max(1, bw))
        report[state] = round(scale, 3)
        # 取景：身体（最收敛的那帧）居中于格子，窗口 = 格子 / scale。
        # 展开帧的光翼/光束超出窗口就裁掉（身体完整在内）。
        w_src = max(1, round(CELL_W / scale))
        h_src = max(1, round(CELL_H / scale))
        bx = round(cx - w_src / 2)
        by = round(cy - h_src / 2)
        for i in range(FRAMES):
            fr = frames[i % len(frames)]
            if not fr.getbbox():
                continue
            view = fr.crop((bx, by, bx + w_src, by + h_src))
            view = view.resize((CELL_W, CELL_H), Image.LANCZOS)
            sheet.alpha_composite(view, (i * CELL_W, row * CELL_H))

    apply_facing_rule(sheet)
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / "spritesheet.webp"
    sheet.save(path, "WEBP", lossless=True, quality=100, method=6)
    (outdir / "pet.json").write_text(
        json.dumps({"id": pet_id, "displayName": display_name, "description": desc,
                    "spritesheetPath": "spritesheet.webp"},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    synth_jump(sheet, jump_scale)
    sheet.save(path, "WEBP", lossless=True, quality=100, method=6)
    (outdir / "build_report.json").write_text(
        json.dumps({"body_h": BODY_H, "body_max_w": BODY_MAX_W, "row_scale": report},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def apply_facing_rule(sheet: Image.Image) -> None:
    """row1 = per-cell mirror of row0, row2 = row0 (in place)."""
    for i in range(FRAMES):
        f = sheet.crop((i * CELL_W, 0, (i + 1) * CELL_W, CELL_H)).copy()
        sheet.paste(f.transpose(Image.FLIP_LEFT_RIGHT), (i * CELL_W, CELL_H))
        sheet.paste(f, (i * CELL_W, 2 * CELL_H))


def synth_jump(sheet: Image.Image, scale: float = 0.85) -> list[int]:
    """Rewrite row 4 as a hop derived from the idle row (in place).

    A 192 px character in a 208 px cell has 8 px of headroom, so a visible hop
    requires shrinking the row; every cell shrinks by the same factor so the row
    stays self-consistent. Returns the bbox tops of the rebuilt cells — a top
    below 2 means the head is clipped.
    """
    idle = [sheet.crop((i * CELL_W, 0, (i + 1) * CELL_W, CELL_H)).copy() for i in range(FRAMES)]
    for i, cell in enumerate(idle):
        sy, dy = JUMP_CURVE[i]
        bb = cell.getbbox()
        if bb:
            cell = cell.crop(bb)
        w = max(1, round(cell.width * scale))
        h = max(1, round(cell.height * sy * scale))
        im = cell.resize((w, h), Image.LANCZOS)
        out = Image.new("RGBA", (CELL_W, CELL_H), (0, 0, 0, 0))
        y = max(1, min(JUMP_BOTTOM - h + dy, JUMP_BOTTOM - h))
        out.alpha_composite(im, ((CELL_W - w) // 2, y))
        sheet.paste(out, (i * CELL_W, 4 * CELL_H))
    tops = []
    for i in range(FRAMES):
        bb = sheet.crop((i * CELL_W, 4 * CELL_H, (i + 1) * CELL_W, 5 * CELL_H)).getbbox()
        tops.append(bb[1] if bb else -1)
    return tops
