"""Skill VFX: fetch, screen, and paint behind the character.

Two hard-won rules shape this module:

* **Effects sit under the character.** Layers are painted first and the pet
  cells are composited on top, so an effect physically cannot cover the
  character. `verify.char_untouched` proves it numerically.
* **A fixed crop rect, not a per-frame bbox fit.** Fitting every frame to the
  same size destroys an effect's growth and blows a tiny first frame up into a
  full-size slab — that is what turned 索伦森's idle ring into a giant hoop
  around a small character. The rect is the union of the frames actually used.

`halo` layers are procedural glows, not game art; the UI labels them as such.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PIL import Image, ImageEnhance

from . import sources, swf
from .analyze import frames_of
from .config import CELL_H, CELL_W, FRAMES

# rows that may carry an effect (row1/row2 are derived from row0)
EFFECT_ROWS = [0, 3, 4, 5, 6, 7, 8]
ROW_LABEL = {0: "idle", 3: "wave", 4: "jump", 5: "fail", 6: "wait", 7: "run", 8: "review"}


# ------------------------------------------------------------ screening ----
def frame_alpha(path: Path) -> dict:
    """Transparency profile of one effect frame."""
    im = Image.open(path).convert("RGBA")
    a = im.getchannel("A")
    bb = a.getbbox()
    if bb is None:
        return {"idx": int(path.stem) if path.stem.isdigit() else -1, "empty": True}
    hist = a.crop(bb).histogram()
    total = max(1, sum(hist))
    return {
        "idx": int(path.stem) if path.stem.isdigit() else -1,
        "bbox": list(bb),
        "size": [bb[2] - bb[0], bb[3] - bb[1]],
        "transparent": sum(hist[:20]) / total,
        "faint": sum(hist[20:60]) / total,
        "solid": sum(hist[120:]) / total,
        "empty": False,
    }


def screen(group_dir: Path) -> list[dict]:
    """Score every frame of an exported effect group.

    A frame is usable when its artwork is mostly see-through: a mostly opaque
    bbox paints a coloured slab over the desktop, and a frame that is nearly
    all faint haze turns into a dirty fog once it is shrunk.
    """
    out = []
    for f in frames_of(Path(group_dir)):
        s = frame_alpha(f)
        if s["empty"]:
            continue
        s["ok"] = bool(s["transparent"] > 0.55 and s["solid"] < 0.45
                       and s["faint"] < 0.35 and min(s["size"]) >= 24)
        out.append(s)
    return out


def pick_frames(scores: list[dict], n: int = FRAMES) -> list[int] | None:
    """Evenly sample n usable frames; None when fewer than n survive."""
    ok = [s for s in scores if s["ok"]]
    if len(ok) < n:
        return None
    step = (len(ok) - 1) / (n - 1)
    return [ok[round(i * step)]["idx"] for i in range(n)]


def union_rect(scores: list[dict], idx: list[int]) -> list[int] | None:
    boxes = [s["bbox"] for s in scores if s["idx"] in idx and "bbox" in s]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


# --------------------------------------------------------------- recipe ----
def auto_recipe(effects: list[dict], quiet_rows: tuple[int, ...] = (5,)) -> dict:
    """Assign screened effects to rows, round-robin, strongest first.

    `effects` items are {sid, name, group, scores, frames, rect}. Rows listed in
    `quiet_rows` (the failure row by default) only get a dim halo: a bright
    effect behind a defeated character reads as noise.
    """
    usable = [e for e in effects if e.get("frames")]
    usable.sort(key=lambda e: -e.get("score", 0.0))
    recipe: dict[str, list] = {}
    k = 0
    for row in EFFECT_ROWS:
        layers = []
        if row == 0:
            layers.append(["halo", [150, 170, 235], 175, 176, 176, 0, 0])
        elif row == 7:
            layers.append(["halo", [225, 90, 110], 205, 186, 186, 0, 0])
        elif row == 5:
            layers.append(["halo", [110, 100, 130], 165, 170, 170, 0, 0])
        else:
            layers.append(["halo", [150, 130, 220], 185, 178, 178, 0, 0])
        if usable and row not in quiet_rows:
            e = usable[k % len(usable)]
            k += 1
            layers.append([e["group"], e["frames"], 0.45, 0, 124, 124, 0, 0,
                           1.0, 1.0, e["rect"]])
        recipe[str(row)] = layers
    return recipe


def save_recipe(recipe: dict, path: Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(recipe, ensure_ascii=False, indent=2),
                          encoding="utf-8")


# ------------------------------------------------------------- painting ----
def _halo(size, color, peak: int) -> Image.Image:
    import math
    w, h = size
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    px = img.load()
    cx, cy = (w - 1) / 2, (h - 1) / 2
    rx, ry = max(1.0, w / 2), max(1.0, h / 2)
    for y in range(h):
        for x in range(w):
            d = math.hypot((x - cx) / rx, (y - cy) / ry)
            if d >= 1:
                continue
            a = int(peak * (1 - d) ** 2)
            if a:
                px[x, y] = (color[0], color[1], color[2], a)
    return img


def _hue_shift(im: Image.Image, delta: int) -> Image.Image:
    if not delta:
        return im
    hsv = im.convert("RGB").convert("HSV")
    h, s, v = hsv.split()
    h = h.point(lambda x: (x + delta) % 256)
    out = Image.merge("HSV", (h, s, v)).convert("RGB").convert("RGBA")
    out.putalpha(im.getchannel("A"))
    return out


def _tone(im: Image.Image, mul: float, sat: float) -> Image.Image:
    rgb = im.convert("RGB")
    if sat != 1.0:
        rgb = ImageEnhance.Color(rgb).enhance(sat)
    if mul != 1.0:
        rgb = rgb.point(lambda v: max(0, min(255, int(v * mul))))
    out = rgb.convert("RGBA")
    out.putalpha(im.getchannel("A"))
    return out


def apply(base_sheet: Path, recipe: dict, fx_root: Path, outdir: Path) -> Path:
    """Paint the recipe's layers under the character and write a new sheet.

    The base sheet must NOT already carry an effect on the target rows: the pet
    cells are copied from it, so an old effect would survive.
    """
    base = Image.open(base_sheet).convert("RGBA")
    sheet = base.copy()
    fx_root = Path(fx_root)
    for row_s, layers in recipe.items():
        row = int(row_s)
        pet = [base.crop((i * CELL_W, row * CELL_H, (i + 1) * CELL_W, (row + 1) * CELL_H))
               for i in range(FRAMES)]
        sheet.paste(Image.new("RGBA", (CELL_W * 8, CELL_H), (0, 0, 0, 0)), (0, row * CELL_H))
        for layer in layers:
            if layer[0] == "halo":
                color, peak, hw, hh, hdx, hdy = layer[1:7]
                art = _halo((hw, hh), tuple(color), peak)
                for i in range(FRAMES):
                    cell = Image.new("RGBA", (CELL_W, CELL_H), (0, 0, 0, 0))
                    cell.alpha_composite(art, ((CELL_W - hw) // 2 + hdx, (CELL_H - hh) // 2 + hdy))
                    sheet.alpha_composite(cell, (i * CELL_W, row * CELL_H))
                continue
            sprite, idx, opacity, delta, max_w, max_h, dx, dy = layer[:8]
            mul = layer[8] if len(layer) > 8 else 1.0
            sat = layer[9] if len(layer) > 9 else 1.0
            rect = tuple(layer[10]) if len(layer) > 10 else None
            d = fx_root / sprite
            for i, k in enumerate(idx[:FRAMES]):
                p = d / f"{k}.png"
                if not p.exists():
                    continue
                im = Image.open(p).convert("RGBA")
                if rect:
                    art = im.crop(rect)
                else:
                    bb = im.getchannel("A").point(lambda v: 255 if v >= 24 else 0).getbbox()
                    if not bb:
                        continue
                    art = im.crop(bb)
                r = min(max_w / art.width, max_h / art.height)
                art = art.resize((max(1, round(art.width * r)), max(1, round(art.height * r))),
                                 Image.LANCZOS)
                art = _hue_shift(art, delta)
                if mul != 1.0 or sat != 1.0:
                    art = _tone(art, mul, sat)
                art.putalpha(art.getchannel("A").point(lambda x: int(x * opacity)))
                cell = Image.new("RGBA", (CELL_W, CELL_H), (0, 0, 0, 0))
                cell.alpha_composite(art, ((CELL_W - art.width) // 2 + dx,
                                           (CELL_H - art.height) // 2 + dy))
                sheet.alpha_composite(cell, (i * CELL_W, row * CELL_H))
        for i in range(FRAMES):
            sheet.alpha_composite(pet[i], (i * CELL_W, row * CELL_H))

    from .build import apply_facing_rule
    apply_facing_rule(sheet)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    path = outdir / "spritesheet.webp"
    sheet.save(path, "WEBP", lossless=True, quality=100, method=6)
    src_json = Path(base_sheet).parent / "pet.json"
    if src_json.exists():
        shutil.copyfile(src_json, outdir / "pet.json")
    return path


# ---------------------------------------------------------- skill fetch ----
def fetch_skills(pid: int, skills: list[dict], workdir: Path,
                 limit: int | None = None, progress=None) -> list[dict]:
    """Download, export and screen a pet's own skill effects.

    Only the pet's own skills are used — never another species' effect.

    `skills` is expected to be already narrowed to the ones we want: the
    pipeline passes the LAST 10 of the skill bar, because the early skills are
    generic filler (拍打 / 鸣叫 / 泡沫) and the late ones carry the pet's
    signature effects. Pass `limit` only to further truncate.
    """
    out = []
    workdir = Path(workdir)
    picked = skills if limit is None else skills[:limit]
    total = max(1, len(picked))
    for i, sk in enumerate(picked):
        if progress:
            progress(f"技能 {sk['id']} {sk.get('name', '')} ({i + 1}/{total})", i / total)
        got = sources.fetch_skill(sk["id"], workdir)
        if not got:
            continue
        exp = workdir / "fx" / str(sk["id"])
        try:
            groups = swf.export_sprites(got["path"], exp, timeout=300)
        except Exception:
            continue
        best = None
        for gname in groups:
            scores = screen(exp / gname)
            frames = pick_frames(scores)
            if not frames:
                continue
            rect = union_rect(scores, frames)
            ok = [s for s in scores if s["ok"]]
            score = (sum(s["transparent"] for s in ok) / len(ok)
                     - sum(s["solid"] for s in ok) / len(ok))
            cand = {"sid": sk["id"], "name": sk.get("name", ""), "group": f"{sk['id']}/{gname}",
                    "frames": frames, "rect": rect, "score": round(score, 3),
                    "source": got["source"]}
            if best is None or cand["score"] > best["score"]:
                best = cand
        if best:
            out.append(best)
    return out
