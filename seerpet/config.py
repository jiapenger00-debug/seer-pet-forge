"""Paths, constants and the atlas contract.

Everything that knows where things live on disk lives here, so the rest of the
package never hardcodes a path.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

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
    """Local seer resource pack, if present.

    Override with SEERPET_RESOURCE. Returns None when nothing is configured or
    the directory does not exist, so callers fall back to the online mirror.
    """
    cand = _env_path("SEERPET_RESOURCE", Path("D:/seer资源/serverFile/resource"))
    return cand if cand.is_dir() else None


# ------------------------------------------------------------- ffdec/jre ----
def java_exe() -> Path | None:
    """Prefer the bundled jlink JRE, then SEERPET_JAVA, then PATH."""
    bundled = BUNDLED_TOOLS / "jre" / "bin" / ("java.exe" if sys.platform == "win32" else "java")
    if bundled.exists():
        return bundled
    env = os.environ.get("SEERPET_JAVA")
    if env and Path(env).exists():
        return Path(env)
    for cand in (r"D:/video/seer_pets/tools/jdk/jdk-21.0.13.1+2/bin/java.exe",):
        if Path(cand).exists():
            return Path(cand)
    return None


def ffdec_jar() -> Path | None:
    for cand in (BUNDLED_TOOLS / "ffdec" / "ffdec.jar",
                 Path("D:/video/seer_pets/tools/ffdec/ffdec.jar")):
        if cand.exists():
            return cand
    return None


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
