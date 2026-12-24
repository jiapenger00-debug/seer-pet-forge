"""Build the app icon from an installed pet.

The default PyInstaller icon (blue floppy + Python snake) is ugly and says
nothing about what the app does. This renders a rounded gradient tile with a
pet's idle frame on top and writes a multi-size .ico.

    python tools/make_icon.py --slug suola --out assets/icon.ico
    python tools/make_icon.py --slug suola --preview scratch/icon_preview.png
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from seerpet import config  # noqa: E402

SIZES = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
GRADIENTS = {
    "night": ((38, 50, 96), (16, 18, 32)),
    "ice": ((88, 156, 214), (30, 62, 110)),
    "ember": ((214, 108, 60), (96, 30, 24)),
    "jade": ((72, 168, 128), (22, 66, 58)),
}


def tile(size: int, top: tuple, bottom: tuple, radius: float = 0.22) -> Image.Image:
    """Rounded square with a vertical gradient and a thin lighter rim."""
    grad = Image.new("RGBA", (size, size))
    draw = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / max(size - 1, 1)
        col = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
        draw.line([(0, y), (size, y)], fill=col)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=int(size * radius), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(grad, (0, 0), mask)
    return out


def sprite_cell(slug: str) -> Image.Image | None:
    sheet = config.pets_dir() / slug / "spritesheet.webp"
    if not sheet.exists():
        return None
    with Image.open(sheet) as im:
        cell = im.convert("RGBA").crop((0, 0, config.CELL_W, config.CELL_H))
    bbox = cell.getbbox()
    return cell.crop(bbox) if bbox else cell


def compose(cell: Image.Image, gradient: str = "night", size: int = 512,
            fill: float = 0.78) -> Image.Image:
    top, bottom = GRADIENTS[gradient]
    base = tile(size, top, bottom)
    box = int(size * fill)
    w, h = cell.size
    scale = min(box / w, box / h)
    spr = cell.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    # sit slightly below centre: characters read better with their feet low
    x = (size - spr.width) // 2
    y = (size - spr.height) // 2 + int(size * 0.04)
    base.alpha_composite(spr, (x, min(y, size - spr.height)))
    return base


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", default="suola")
    ap.add_argument("--gradient", default="night", choices=sorted(GRADIENTS))
    ap.add_argument("--fill", type=float, default=0.78,
                    help="角色占图标边长的比例；主体偏小的精灵调大到 0.9")
    ap.add_argument("--out", default=str(ROOT / "assets" / "icon.ico"))
    ap.add_argument("--preview")
    args = ap.parse_args()

    cell = sprite_cell(args.slug)
    if cell is None:
        print(f"✗ 没找到已装桌宠 {args.slug}", file=sys.stderr)
        return 1

    icon = compose(cell, args.gradient, fill=args.fill)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    icon.save(out, format="ICO", sizes=SIZES)
    print(f"✓ {out}  ({out.stat().st_size} B, {len(SIZES)} 个尺寸)")

    if args.preview:
        p = Path(args.preview)
        p.parent.mkdir(parents=True, exist_ok=True)
        # show the real sizes side by side on a dark strip, so the small ones
        # are judged as they actually appear in the taskbar
        strip = Image.new("RGBA", (256 + 128 + 64 + 48 + 32 + 16 + 70, 280), (24, 26, 34, 255))
        x = 10
        for s, _ in SIZES:
            small = icon.resize((s, s), Image.LANCZOS)
            strip.alpha_composite(small, (x, 280 - s - 12))
            x += s + 10
        strip.save(p)
        print(f"✓ 预览 {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
