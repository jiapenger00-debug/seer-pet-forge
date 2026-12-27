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
import math
import shutil
from pathlib import Path

from PIL import Image, ImageEnhance

from . import resolve, sources, swf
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


def _char_tint(base_sheet) -> tuple[int, int, int] | None:
    """Mean colour of the pet's opaque pixels.

    The halo is a procedural glow, so it can be tinted freely: taking the tint
    from the character makes a fire pet glow warm and a purple pet glow violet.
    Before this the colours were fixed cool blues, which only happened to match
    purple pets like 卡鲁耶克 and looked wrong behind an orange one.
    """
    if not base_sheet:
        return None
    try:
        im = Image.open(base_sheet).convert("RGBA")
    except Exception:
        return None
    cell = im.crop((0, 0, CELL_W, CELL_H)).resize((48, 52))
    r = g = b = n = 0
    for R, G, B, A in cell.getdata():
        if A > 128:
            r += R
            g += G
            b += B
            n += 1
    if not n:
        return None
    return r // n, g // n, b // n


def _lift(c: tuple[int, int, int], f: float) -> list[int]:
    return [int(v + (255 - v) * f) for v in c]


def hue_of(rgb: tuple[int, int, int]) -> float:
    import colorsys
    h, _s, _v = colorsys.rgb_to_hsv(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255)
    return h * 360


def hue_affinity(hue: float | None, ref: float | None) -> float:
    """How well an effect's colour sits with the pet's own palette (1 = fits).

    A blue-grey ring behind an orange fire pet reads as "not my VFX" — the
    manual builds always picked colours that matched the character, so the
    automatic picker should prefer them too.
    """
    if hue is None or ref is None:
        return 1.0
    d = abs((hue - ref + 180) % 360 - 180)
    if d <= 45:
        return 1.0
    if d <= 90:
        return 0.75
    return 0.35


def effect_hue(group_dir, frames) -> float | None:
    """Saturation-weighted mean hue of the frames that will actually be used."""
    import colorsys

    acc = []
    for k in frames:
        p = Path(group_dir) / f"{k}.png"
        if not p.exists():
            continue
        try:
            im = Image.open(p).convert("RGBA")
        except Exception:
            continue
        im.thumbnail((64, 64))
        for R, G, B, A in im.getdata():
            if A > 80:
                h, s, v = colorsys.rgb_to_hsv(R / 255, G / 255, B / 255)
                if s > 0.15:
                    acc.append((h * 360, s))
    if not acc:
        return None
    ss = sum(s for _h, s in acc)
    # circular mean so 350° and 10° average to ~0°
    sx = sum(math.cos(math.radians(h)) * s for h, s in acc) / ss
    sy = sum(math.sin(math.radians(h)) * s for h, s in acc) / ss
    return (math.degrees(math.atan2(sy, sx)) + 360) % 360


def halo_colors(base_sheet=None) -> dict[int, list[int]]:
    """Per-row halo colours: the pet's own tint lifted towards white."""
    default = {0: [150, 170, 235], 3: [150, 130, 220], 4: [150, 130, 220],
               5: [110, 100, 130], 6: [150, 130, 220], 7: [225, 90, 110],
               8: [150, 130, 220]}
    tint = _char_tint(base_sheet)
    if not tint:
        return default
    light = _lift(tint, 0.35)
    dim = [int(v * 0.8) for v in _lift(tint, 0.15)]
    hot = _lift(tint, 0.25)
    return {0: light, 3: light, 4: light, 5: dim, 6: light, 7: hot, 8: light}


# rows that carry an effect, most-visible first: the strongest artwork goes to
# idle/run/review, the leftovers to the rows nobody looks at for long
ROW_PRIORITY = [0, 7, 8, 3, 4, 6]
# 176px = the cell minus the 8px margin verify insists on: at 186 the sprite
# touches the cell edge and `verify` fails the bbox check.
FX_SIZE = 176
FX_OPACITY = 0.55


def _effect_score(e: dict, pet_hue: float | None) -> float:
    """How good an effect is as a row's backdrop.

    Power (威力) is the direct evidence of a "big move", so it carries the most
    weight; how much of its bbox the effect fills (`fill`) and how close its
    hue is to the pet's own colour decide the rest. Status moves (power 0/None)
    only get the fill term, so they sink below real attacks.
    """
    aff = hue_affinity(e.get("hue"), pet_hue)
    fill = e.get("fill", e.get("score", 0.0)) or 0.0
    power = e.get("power") or 0
    return power * (0.35 + 0.65 * fill * aff) + 30.0 * fill * aff


def auto_recipe(effects: list[dict], quiet_rows: tuple[int, ...] = (5,),
                base_sheet=None) -> dict:
    """Assign screened effects to rows, strongest first.

    `effects` items are {sid, name, group, scores, frames, rect}. Rows listed in
    `quiet_rows` (the failure row by default) only get a dim halo: a bright
    effect behind a defeated character reads as noise.

    Ranking: see `_effect_score` — power first, then fill × hue affinity.
    """
    usable = [e for e in effects if e.get("frames")]
    tint = _char_tint(base_sheet)
    pet_hue = hue_of(tint) if tint else None
    usable.sort(key=lambda e: -_effect_score(e, pet_hue))
    halos = halo_colors(base_sheet)
    recipe: dict[str, list] = {}
    k = 0
    for row in EFFECT_ROWS:
        layers = [["halo", halos.get(row, [150, 130, 220]),
                   165 if row == 5 else (205 if row == 7 else 175),
                   170 if row == 5 else 174,
                   170 if row == 5 else 174, 0, 0]]
        priority = ROW_PRIORITY.index(row) if row in ROW_PRIORITY else len(ROW_PRIORITY)
        if usable and row not in quiet_rows:
            e = usable[priority % len(usable)]
            layers.append([e["group"], e["frames"], FX_OPACITY, 0,
                           FX_SIZE, FX_SIZE, 0, 0, 1.0, 1.0, e["rect"]])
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
                 limit: int | None = None, progress=None,
                 origin: str = "", exclude: tuple[str, ...] = ()) -> list[dict]:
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
        if str(sk["id"]) in exclude:
            continue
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
            # `fill` = how much of its own bbox the effect actually paints.
            # auto_recipe ranks on it, so a big aura beats a few thin sparks.
            fill = sum(1.0 - s["transparent"] for s in ok) / len(ok)
            cand = {"sid": sk["id"], "name": sk.get("name", ""), "group": f"{sk['id']}/{gname}",
                    "frames": frames, "rect": rect, "score": round(score, 3),
                    "fill": round(fill, 3), "source": got["source"],
                    "hue": effect_hue(exp / gname, frames),
                    "power": resolve.skill_power(sk["id"]),
                    "origin": origin or str(pid)}
            if best is None or cand["fill"] > best.get("fill", 0.0):
                best = cand
        if best:
            out.append(best)
    return out
