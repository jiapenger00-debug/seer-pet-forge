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

# bottom-anchored hop curve: (vertical squash, lift in px)
JUMP_CURVE = [(1.00, 0), (0.96, 2), (1.00, -18), (1.00, -24), (1.00, -10), (0.96, 2)]
JUMP_BOTTOM = 200


def _load_seq(folder: Path, flip: bool) -> list[Image.Image]:
    files = sorted(folder.glob("*.png"), key=lambda p: int(p.stem) if p.stem.isdigit() else 0)
    frames = [Image.open(f).convert("RGBA") for f in files]
    if flip:
        frames = [f.transpose(Image.FLIP_LEFT_RIGHT) for f in frames]
    return frames


def pick(frames: list[Image.Image], n: int = FRAMES) -> list[Image.Image]:
    """Evenly sample n frames; a short clip is padded with its last frame."""
    if not frames:
        return []
    if len(frames) <= n:
        return frames + [frames[-1]] * (n - len(frames))
    step = (len(frames) - 1) / (n - 1)
    return [frames[round(i * step)] for i in range(n)]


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
    ib = [f.getbbox() for f in idle if f.getbbox()]
    iw = max(b[2] - b[0] for b in ib)
    ih = max(b[3] - b[1] for b in ib)
    idle_scale = min(LIMIT_W / iw, LIMIT_H / ih)
    target_h = min(ih * idle_scale, 186)

    sheet = Image.new("RGBA", (CELL_W * COLS, CELL_H * ROWS), (0, 0, 0, 0))
    report = {}
    for row, state in enumerate(STATES):
        frames = _row_frames(seqs, state)
        bbs = [f.getbbox() for f in frames]
        bbs = [b for b in bbs if b]
        if not bbs:
            continue
        uy0, uy1 = min(b[1] for b in bbs), max(b[3] for b in bbs)
        max_h = max(b[3] - b[1] for b in bbs)
        scale = min(target_h / max_h,
                    LIMIT_H / max(1, uy1 - uy0),
                    LIMIT_W / max(b[2] - b[0] for b in bbs))
        report[state] = round(scale, 3)
        for i in range(FRAMES):
            fr = frames[i % len(frames)]
            bb = fr.getbbox()
            if not bb:
                continue
            fr = fr.crop((bb[0], uy0, bb[2], uy1))
            w = max(1, round(fr.width * scale))
            h = max(1, round(fr.height * scale))
            if w > LIMIT_W:
                r = LIMIT_W / w
                w, h = max(1, round(w * r)), max(1, round(h * r))
            fr = fr.resize((w, h), Image.LANCZOS)
            cell = Image.new("RGBA", (CELL_W, CELL_H), (0, 0, 0, 0))
            cell.alpha_composite(fr, ((CELL_W - w) // 2, (CELL_H - h) // 2))
            sheet.alpha_composite(cell, (i * CELL_W, row * CELL_H))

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
        json.dumps({"target_h": round(target_h, 1), "row_scale": report},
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
