"""Install a built pet into the Hermes pets directory and optionally activate it.

An existing package with the same slug is copied to a timestamped backup
directory before being replaced, so an overwrite is always reversible.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import config
from .swf import _no_window


def slugify(name: str, pid: int) -> str:
    """ASCII-only slug — the client uses it as a folder name.

    Chinese names are transliterated to pinyin when pypinyin is available
    (闪光皮皮 → shuangguangpipi, matching the hand-made pets); otherwise the
    id-based fallback `seer<pid>` keeps the name safe.
    """
    import re
    raw = (name or "").strip()
    if raw and not raw.isascii():
        try:
            from pypinyin import lazy_pinyin
            raw = "".join(lazy_pinyin(raw))
        except Exception:
            raw = ""
    s = re.sub(r"[^a-zA-Z0-9]+", "", raw).lower()
    return s or f"seer{pid}"


def backup_dir() -> Path:
    """Where install backups go. Deliberately OUTSIDE pets/: a backup sitting
    inside pets/ has a pet.json, so Hermes and the rotation script would list
    it as a real pet (that is how 魔焰猩猩's backup showed up as pet #24)."""
    return config.hermes_home() / "pets_backup"


def _is_pet_dir(p: Path) -> bool:
    return p.is_dir() and (p / "pet.json").exists() and ".bak-" not in p.name


def install(sheet_dir: Path, slug: str, display_name: str, description: str,
            select: bool = False, backup: bool = True) -> dict:
    """Copy a finished pet package into <HERMES_HOME>/pets/<slug>/.

    Returns {dir, backup, selected, message}.
    """
    sheet_dir = Path(sheet_dir)
    src_sheet = sheet_dir / "spritesheet.webp"
    if not src_sheet.exists():
        raise FileNotFoundError(src_sheet)
    dest = config.pets_dir() / slug
    backup_path = None
    if dest.exists() and backup:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup_path = backup_dir() / f"{slug}-{stamp}"
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(dest, backup_path)
    dest.mkdir(parents=True, exist_ok=True)
    # Atomic replace: a crash or a parallel repaint (stage_paint rewriting the
    # source) must never leave a 0-byte sheet inside pets/ — Hermes then shows
    # an empty pet and the slug looks installed but is broken.
    tmp = dest / "spritesheet.webp.tmp"
    shutil.copyfile(src_sheet, tmp)
    if tmp.stat().st_size != src_sheet.stat().st_size or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"图集拷贝不完整：{src_sheet}（{src_sheet.stat().st_size} B）→ "
            f"{tmp.name}（{tmp.stat().st_size if tmp.exists() else 0} B）")
    os.replace(tmp, dest / "spritesheet.webp")
    (dest / "pet.json").write_text(
        json.dumps({"id": slug, "displayName": display_name,
                    "description": description,
                    "spritesheetPath": "spritesheet.webp"},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    for extra in ("preview.png",):
        p = sheet_dir / extra
        if p.exists():
            shutil.copyfile(p, dest / extra)

    out = {"dir": str(dest), "backup": str(backup_path) if backup_path else None,
           "selected": False, "message": ""}
    if select:
        out["message"] = _select(slug)
        out["selected"] = "active pet set" in out["message"] or "display.pet.slug" in out["message"]
    return out


def _select(slug: str) -> str:
    """Activate a pet through the Hermes CLI (never by editing config.yaml)."""
    exe = config.hermes_cli()
    if not exe:
        return "找不到 hermes.exe，跳过激活（宠物已安装，手动在设置里选）"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    try:
        p = subprocess.run([str(exe), "pets", "select", slug],
                           env=env, capture_output=True, text=True, timeout=120,
                           encoding="utf-8", errors="replace", **_no_window())
    except Exception as exc:
        return f"激活失败：{type(exc).__name__}: {exc}"
    return (p.stdout or p.stderr or "").strip()


def select(slug: str) -> dict:
    """Activate an already-installed pet. Returns {ok, message}.

    Goes through the Hermes CLI rather than editing config.yaml, so the
    client picks the change up the same way it does from the settings UI.
    """
    if slug not in installed():
        return {"ok": False, "message": f"没装这只：{slug}"}
    msg = _select(slug)
    ok = "active pet set" in msg or "display.pet.slug" in msg
    return {"ok": ok, "message": msg}


def doctor() -> str:
    exe = config.hermes_cli()
    if not exe:
        return "找不到 hermes.exe"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    p = subprocess.run([str(exe), "pets", "doctor"], env=env,
                       capture_output=True, text=True, timeout=120,
                       encoding="utf-8", errors="replace", **_no_window())
    return (p.stdout or p.stderr or "").strip()


def installed() -> list[str]:
    d = config.pets_dir()
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if _is_pet_dir(p))


def active_slug() -> str:
    """The pet Hermes is currently showing (display.pet.slug in config.yaml)."""
    try:
        text = (config.hermes_home() / "config.yaml").read_text(encoding="utf-8")
    except OSError:
        return ""
    in_display = in_pet = False
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        ind = len(raw) - len(raw.lstrip())
        if ind == 0:
            in_display = s.startswith("display:")
            in_pet = False
        elif in_display and ind == 2:
            in_pet = s.startswith("pet:")
        elif in_display and in_pet and ind == 4 and s.startswith("slug:"):
            return s.split(":", 1)[1].strip().strip("'\"")
    return ""


def trash_dir() -> Path:
    """Where deleted pets go. Deliberately OUTSIDE pets/, so neither Hermes
    nor the rotation script can see a deleted pet."""
    return config.hermes_home() / "pets_trash"


def delete(slug: str) -> dict:
    """Remove an installed pet, moving it to the trash so it stays recoverable.

    The active pet is refused: deleting it would leave display.pet.slug
    pointing at a directory that no longer exists.
    """
    src = config.pets_dir() / slug
    if not (src / "pet.json").exists():
        return {"ok": False, "message": f"没装这只：{slug}"}

    if active_slug() == slug:
        return {"ok": False, "message": f"{slug} 是当前桌宠，先切到别的再删"}

    dest = trash_dir() / f"{slug}-{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
    except OSError as exc:
        return {"ok": False, "message": f"删除失败：{exc}"}
    return {"ok": True, "moved_to": str(dest)}


def gallery() -> list[dict]:
    """Installed pets with an idle-frame thumbnail, for the UI home view.

    The thumbnail is the first cell of row 0 (idle) at native 192x208, so what
    the grid shows is exactly what lands on the desktop.
    """
    import base64
    import io

    from PIL import Image

    d = config.pets_dir()
    if not d.is_dir():
        return []
    out: list[dict] = []
    for p in sorted(d.iterdir()):
        meta_p = p / "pet.json"
        sheet = p / "spritesheet.webp"
        if not (p.is_dir() and meta_p.exists() and sheet.exists()):
            continue
        if ".bak-" in p.name:            # a stray backup, not a pet
            continue
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        thumb = ""
        try:
            with Image.open(sheet) as im:
                cell = im.convert("RGBA").crop((0, 0, config.CELL_W, config.CELL_H))
                buf = io.BytesIO()
                cell.save(buf, "PNG")
            thumb = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        except Exception:
            thumb = ""
        out.append({"slug": p.name,
                    "name": meta.get("displayName", p.name),
                    "description": meta.get("description", ""),
                    "thumb": thumb})
    return out
