"""Paths, constants and the atlas contract.

Everything that knows where things live on disk lives here, so the rest of the
package never hardcodes a path.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

_RES_CACHE: Path | None = None   # cached result of resource auto-detection
_RES_DONE = False

# ---------------------------------------------------------------- atlas ----
CELL_W, CELL_H = 192, 208
COLS, ROWS = 8, 9
FRAMES = 6                      # only the first 6 cells of a row are played
PAD = 8
LIMIT_W, LIMIT_H = CELL_W - PAD * 2, CELL_H - PAD * 2

STATES = [
    "idle", "running-right", "running-left", "waving",
    "jumping", "failed", "waiting", "running", "review",
]
# row index -> state key used by plan.json
PLAN_STATES = ["idle", "waving", "failed", "waiting", "running", "review"]

# desktop state -> row mapping (mirrors what the Hermes client does)
DESKTOP_MAP = {"toolRunning": 7, "reasoning": 8, "busy": 7}

# ---------------------------------------------------------------- paths ----
def _app_dir() -> Path:
    """Project root in a source run, the PyInstaller bundle root when frozen.

    PyInstaller unpacks --add-data into sys._MEIPASS, so the bundled JRE and
    ffdec are found there; using __file__ alone would point at a path that does
    not exist inside the frozen exe.
    """
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


APP_DIR = _app_dir()
BUNDLED_TOOLS = APP_DIR / "tools"


def _env_path(name: str, default: Path) -> Path:
    v = os.environ.get(name)
    return Path(v) if v else default


def hermes_home() -> Path:
    """HERMES_HOME, else the Windows default, else ~/.hermes."""
    v = os.environ.get("HERMES_HOME")
    if v:
        return Path(v)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "hermes"
    return Path.home() / ".hermes"


def pets_dir() -> Path:
    return hermes_home() / "pets"


def workspace() -> Path:
    """Scratch root for per-pet build artefacts."""
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / ".cache"
    return _env_path("SEERPET_WORK", base / "seerpet" / "work")


def resource_root() -> Path | None:
    """Local seer resource pack (an unpacked serverFile/resource).

    Order: $SEERPET_RESOURCE → the path saved in the UI → auto-detection.
    Nothing ships in the repo: leaving all of them empty makes every fetch go
    to the online mirror (see `sources.fetch_pet`). Auto-detection looks for
    `<drive>:/seer资源/serverFile/resource` so a local pack is used without any
    configuration.
    """
    v = os.environ.get("SEERPET_RESOURCE")
    if v:
        p = Path(v)
        return p if p.is_dir() else None
    saved = load_user_settings().get("resource")
    if saved:
        p = Path(saved)
        if looks_like_resource(p):
            return p
    return _detected_resource()


def _detected_resource() -> Path | None:
    global _RES_CACHE, _RES_DONE
    if not _RES_DONE:
        _RES_DONE = True
        _RES_CACHE = detect_resource()
        if _RES_CACHE:
            try:
                save_user_setting("resource", str(_RES_CACHE))
            except OSError:
                pass
    return _RES_CACHE or None


def detect_resource() -> Path | None:
    """Find an unpacked serverFile/resource on any fixed drive."""
    roots = [Path(f"{d}:/") for d in "CDEFGH"] + [Path.home()]
    for root in roots:
        for rel in (("seer资源", "serverFile", "resource"), ("seer资源", "resource"),
                    ("seer资源", "serverFile"), ("serverFile", "resource"),
                    ("seer资源",)):
            try:
                if looks_like_resource(root.joinpath(*rel)):
                    return root.joinpath(*rel)
            except OSError:
                continue
    return None


def looks_like_resource(p: Path) -> bool:
    """True when `p` is an unpacked resource pack (has the swf tree)."""
    try:
        return p.is_dir() and any((p / d).is_dir() for d in
                                  ("fightResource", "groupFightResource", "pet"))
    except OSError:
        return False


# ------------------------------------------------------------- settings ----
def user_settings_path() -> Path:
    """Per-user settings (resource path …); outside the repo, never committed."""
    return workspace().parent / "settings.json"


def load_user_settings() -> dict:
    try:
        return json.loads(user_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_user_setting(key: str, value: str) -> None:
    d = load_user_settings()
    if value:
        d[key] = value
    else:
        d.pop(key, None)
    p = user_settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    global _RES_DONE
    if key == "resource":
        _RES_DONE = False


# ------------------------------------------------------------- ffdec/jre ----
def _java_name() -> str:
    return "java.exe" if sys.platform == "win32" else "java"


def java_exe() -> Path | None:
    """Bundled JRE → $SEERPET_JAVA → $JAVA_HOME → java on PATH."""
    bundled = BUNDLED_TOOLS / "jre" / "bin" / _java_name()
    if bundled.exists():
        return bundled
    env = os.environ.get("SEERPET_JAVA")
    if env and Path(env).exists():
        return Path(env)
    home = os.environ.get("JAVA_HOME")
    if home:
        cand = Path(home) / "bin" / _java_name()
        if cand.is_file():
            return cand
    hit = shutil.which("java")
    return Path(hit) if hit else None


def ffdec_dir() -> Path | None:
    """Directory holding ffdec.jar (+ its lib/ and flashlib/) if we can find one.

    `python -m seerpet setup` drops a copy in tools/ffdec; SEERPET_FFDEC may
    point at another unpack (directory or the jar itself).
    """
    bundled = BUNDLED_TOOLS / "ffdec"
    if (bundled / "ffdec.jar").exists():
        return bundled
    env = os.environ.get("SEERPET_FFDEC")
    if env:
        p = Path(env)
        if p.is_file() and p.name.lower() == "ffdec.jar":
            return p.parent
        if (p / "ffdec.jar").exists():
            return p
    return None


def ffdec_jar() -> Path | None:
    d = ffdec_dir()
    return d / "ffdec.jar" if d else None


def hermes_cli() -> Path | None:
    """hermes.exe inside the Hermes venv (profile-aware)."""
    home = hermes_home()
    hits = sorted(home.glob("installs/*/environments/*/venv/Scripts/hermes.exe"))
    if hits:
        return hits[-1]
    v = os.environ.get("HERMES_BIN")
    return Path(v) if v and Path(v).exists() else None


# --------------------------------------------------------------- online ----
ONLINE_BASE = "https://seer.61.com/resource"
WIKI_API = "https://wiki.biligame.com/seer/api.php"
WIKI_PAGE = "https://wiki.biligame.com/seer/精灵:{pid}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

# jlink module set that ffdec actually needs (java.compiler is mandatory:
# without it ffdec dies with NoClassDefFoundError javax/tools/JavaFileManager)
JRE_MODULES = [
    "java.base", "java.desktop", "java.logging", "java.xml", "java.naming",
    "java.management", "java.compiler", "java.scripting", "java.sql",
    "java.prefs", "java.instrument", "java.net.http", "java.security.jgss",
    "jdk.unsupported", "jdk.crypto.ec",
]
