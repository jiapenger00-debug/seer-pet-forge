"""Locate a pet / skill SWF: local resource pack first, online mirror second.

The online mirror returns 301 to https and needs a redirect-following fetch;
the downloaded file was byte-identical to the local copy for pet 2000
(md5 acf1fe01a601eea2a25a3a91fa651432), so the fallback is trustworthy.
"""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from . import config

# search order for a pet body SWF, high-res battle pack first
PET_DIRS = ["fightResource/pet/swf", "groupFightResource/pet/swf", "pet/swf"]
SKILL_DIRS = ["fightResource/skill/swf", "groupFightResource/skill/swf"]


def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _local(root: Path, subdirs: list[str], name: str) -> Path | None:
    for sub in subdirs:
        p = root / sub / name
        if p.exists():
            return p
    return None


def _download(url: str, dest: Path, timeout: int = 60) -> Path | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": config.UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
    except Exception:
        return None
    if len(data) < 512 or data[:3] not in (b"CWS", b"FWS", b"ZWS"):
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest


def fetch_pet(pid: int, workdir: Path) -> dict:
    """Return {path, source, md5, size}.

    `source` is "local" or "online"; the workdir copy is always what later
    stages read, so paths stay ASCII for ffdec.
    """
    name = f"{pid}.swf"
    dest = workdir / f"pet{pid}.swf"
    root = config.resource_root()
    if root:
        p = _local(root, PET_DIRS, name)
        if p:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or md5(dest) != md5(p):
                dest.write_bytes(p.read_bytes())
            return {"path": dest, "source": "local", "md5": md5(dest),
                    "size": dest.stat().st_size, "origin": str(p)}
    url = f"{config.ONLINE_BASE}/fightResource/pet/swf/{name}"
    p = _download(url, dest)
    if p:
        return {"path": p, "source": "online", "md5": md5(p),
                "size": p.stat().st_size, "origin": url}
    raise FileNotFoundError(
        f"找不到精灵 {pid} 的 SWF：本地资源包没有，线上 {url} 也不可达")


def fetch_skill(sid: int, workdir: Path) -> dict | None:
    """Skill VFX SWF. Returns None when neither source has it."""
    name = f"{sid}.swf"
    dest = workdir / "skills" / f"{sid}.swf"
    root = config.resource_root()
    if root:
        p = _local(root, SKILL_DIRS, name)
        if p:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or md5(dest) != md5(p):
                dest.write_bytes(p.read_bytes())
            return {"path": dest, "source": "local", "md5": md5(dest)}
    url = f"{config.ONLINE_BASE}/fightResource/skill/swf/{name}"
    p = _download(url, dest)
    if p:
        return {"path": p, "source": "online", "md5": md5(p)}
    return None
