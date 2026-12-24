"""The desktop-pet auto-rotation switch.

Rotation itself lives outside this app: a no_agent cron job runs
``<HERMES_HOME>/scripts/pet_rotate.py``. This module only flips the ``paused``
flag in that script's config file, so the UI never has to touch the cron job
(and a paused rotation costs nothing — the script just logs "skip: paused").

Writes are confined to ``pet_rotate_config.json`` (and, on resume,
``state.json``'s ``next_switch_at`` so a long pause does not cause an instant
swap the moment it is switched back on).
"""
from __future__ import annotations

import json
import random
import time
from pathlib import Path

from . import config


def script_file() -> Path:
    return config.hermes_home() / "scripts" / "pet_rotate.py"


def config_file() -> Path:
    return config.hermes_home() / "scripts" / "pet_rotate_config.json"


def state_file() -> Path:
    return config.hermes_home() / "cache" / "pet_rotate" / "state.json"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_config() -> dict:
    return _read_json(config_file())


def status() -> dict:
    cfg = read_config()
    st = _read_json(state_file())
    nxt = st.get("next_switch_at")
    mins = None
    if isinstance(nxt, (int, float)) and nxt > time.time():
        mins = int((nxt - time.time()) / 60) + 1
    return {
        "available": script_file().exists(),
        "paused": bool(cfg.get("paused", False)),
        "interval_min": int(cfg.get("interval_min_minutes", 20)),
        "interval_max": int(cfg.get("interval_max_minutes", 70)),
        "next_in_minutes": mins,
        "last_switch": st.get("last_switch"),
        "last_from": st.get("last_from"),
        "last_to": st.get("last_to"),
        "count": int(st.get("count", 0) or 0),
        "config_file": str(config_file()),
    }


def set_paused(paused: bool) -> dict:
    """Flip the rotation switch. Returns the new status."""
    cfg = read_config()
    cfg["paused"] = bool(paused)
    cfg_file = config_file()
    cfg_file.parent.mkdir(parents=True, exist_ok=True)
    cfg_file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    if not paused:
        # A long pause leaves next_switch_at in the past, which would swap the
        # pet on the very next cron tick — right after the user picked one by
        # hand. Push it out by one interval instead.
        lo = int(cfg.get("interval_min_minutes", 20))
        hi = max(int(cfg.get("interval_max_minutes", 70)), lo)
        delay = random.randint(lo, hi)
        st_file = state_file()
        st = _read_json(st_file)
        st["next_switch_at"] = time.time() + delay * 60
        try:
            st_file.parent.mkdir(parents=True, exist_ok=True)
            st_file.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    return status()
