"""Render the previews a human actually judges: a labelled 9-row sheet and
true-scale 192x208 GIFs composited on a desktop-like background.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .config import CELL_H, CELL_W, FRAMES, ROWS

ROW_NAMES = ["idle", "run-r", "run-l", "wave", "jump", "fail", "wait", "run", "review"]
ROW_CN = ["待机", "右移", "左移", "完成", "待办清空", "失败", "等输入", "回复中", "思考"]
WALL = (145, 161, 159)
_FONT_CANDIDATES = ["C:/Windows/Fonts/msyh.ttc",
                    "/System/Library/Fonts/PingFang.ttc",
                    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]


def _font(size: int):
    for p in _FONT_CANDIDATES:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def labelled_sheet(sheet: Path, out: Path, labels: list[str] | None = None,
                   scale: float = 0.75) -> Path:
    """Nine labelled rows on a dark background — the overview image."""
    src = Image.open(sheet).convert("RGBA")
    labels = labels or [f"{n} {c}" for n, c in zip(ROW_NAMES, ROW_CN)]
    w, h = int(CELL_W * scale), int(CELL_H * scale)
    LW = 190
    canvas = Image.new("RGB", (LW + FRAMES * w + 12, ROWS * h + 12), (24, 24, 28))
    d = ImageDraw.Draw(canvas)
    f = _font(13)
    for r in range(ROWS):
        d.text((6, 6 + r * h + h // 2 - 8), labels[r], fill=(232, 232, 236), font=f)
        for c in range(FRAMES):
            cell = src.crop((c * CELL_W, r * CELL_H, (c + 1) * CELL_W, (r + 1) * CELL_H))
            cell = cell.resize((w, h), Image.LANCZOS)
            bg = Image.new("RGBA", (w, h), (38, 38, 44, 255))
            bg.alpha_composite(cell)
            canvas.paste(bg.convert("RGB"), (LW + c * w, 6 + r * h))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out)
    return out


def true_scale(sheet: Path, out_png: Path, rows: list[int] | None = None,
               gif_prefix: Path | None = None) -> list[Path]:
    """Real 192x208 cells on a desktop-like background, plus per-row GIFs.

    Returns the written paths. Judging a downscaled contact sheet is how a pet
    gets called "cute" and then looks wrong on screen — this is the honest view.
    """
    src = Image.open(sheet).convert("RGBA")
    rows = rows or [0, 3, 7, 8]
    strip = Image.new("RGB", (CELL_W * FRAMES, CELL_H * len(rows)), WALL)
    for ri, r in enumerate(rows):
        for i in range(FRAMES):
            cell = src.crop((i * CELL_W, r * CELL_H, (i + 1) * CELL_W, (r + 1) * CELL_H))
            strip.paste(cell, (i * CELL_W, ri * CELL_H), cell)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    strip.save(out_png)
    written = [out_png]
    if gif_prefix:
        for r in rows:
            frames = []
            for i in range(FRAMES):
                cell = src.crop((i * CELL_W, r * CELL_H, (i + 1) * CELL_W, (r + 1) * CELL_H))
                bg = Image.new("RGB", (CELL_W, CELL_H), WALL)
                bg.paste(cell, (0, 0), cell)
                frames.append(bg)
            g = Path(gif_prefix).with_name(Path(gif_prefix).stem + f"_row{r}.gif")
            frames[0].save(g, save_all=True, append_images=frames[1:], duration=180, loop=0)
            written.append(g)
    return written
