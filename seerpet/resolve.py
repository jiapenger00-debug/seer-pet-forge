"""Pet name / id -> canonical seer pet id, and the pet's skill list.

The local resource pack has no name index (verified: no xml/json/csv/txt
anywhere in 6 directory levels), so names are resolved through the BWIKI
redirect API. Results are cached so repeat runs work offline.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import config

_CACHE = config.workspace().parent / "resolve_cache.json"
_TTL = 30 * 24 * 3600


def _get(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": config.UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _cache_load() -> dict:
    try:
        return json.loads(_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _cache_save(d: dict) -> None:
    try:
        _CACHE.parent.mkdir(parents=True, exist_ok=True)
        _CACHE.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _cached(key: str):
    d = _cache_load().get(key)
    if d and time.time() - d.get("t", 0) < _TTL:
        return d.get("v")
    return None


def _store(key: str, value) -> None:
    d = _cache_load()
    d[key] = {"t": time.time(), "v": value}
    _cache_save(d)


def _title_to_pid(title: str) -> int | None:
    m = re.search(r"精灵:(\d+)", title or "")
    return int(m.group(1)) if m else None


def resolve(query: str) -> dict:
    """Resolve a name or id into {id, name, source}.

    Numeric input is taken as the id directly (no network needed).
    """
    q = query.strip()
    if not q:
        raise ValueError("empty query")
    if q.isdigit():
        pid = int(q)
        name = pet_name(pid) or q
        return {"id": pid, "name": name, "source": "direct"}

    key = f"name:{q}"
    hit = _cached(key)
    if hit:
        return hit

    url = (f"{config.WIKI_API}?action=query&titles={urllib.parse.quote(q)}"
           f"&redirects=1&format=json")
    data = json.loads(_get(url).decode("utf-8", "replace"))
    pages = data.get("query", {}).get("pages", {})
    for pid_str, page in pages.items():
        if pid_str == "-1":
            continue
        pid = _title_to_pid(page.get("title", ""))
        if pid:
            name = pet_name(pid) or q
            out = {"id": pid, "name": name, "source": "wiki-redirect"}
            _store(key, out)
            return out
    raise LookupError(f"没找到叫「{q}」的精灵，检查名字或直接填 id")


def _page_url(pid: int) -> str:
    """BWIKI page URL with the non-ASCII title percent-encoded.

    urllib refuses to send a URL containing raw CJK characters, which silently
    turned every name lookup into None.
    """
    return f"https://wiki.biligame.com/seer/{urllib.parse.quote(f'精灵:{pid}')}"


def pet_name(pid: int) -> str | None:
    """Canonical display name from the wiki page title."""
    key = f"petname:{pid}"
    hit = _cached(key)
    if hit is not None:
        return hit
    try:
        html = _get(_page_url(pid)).decode("utf-8", "replace")
    except Exception:
        return None
    m = re.search(r"<title>([^_<]+)_精灵图鉴", html)
    name = m.group(1).strip() if m else None
    if name:
        _store(key, name)
    return name


def skills(pid: int) -> list[dict]:
    """Skill ids for a pet, in page order (ascending learn level).

    Returns [{"id": 10993, "name": "...", "level": 1}, ...]; an empty list when
    the page has no skill table.
    """
    key = f"skills:{pid}"
    hit = _cached(key)
    if hit is not None:
        return hit
    try:
        html = _get(_page_url(pid)).decode("utf-8", "replace")
    except Exception:
        return []
    pat = re.compile(
        r'技能:(\d{4,5})"[^>]*>([^<]{1,20})</a>.{0,600}?（学习等级：(\d+)）',
        re.S,
    )
    seen: dict[str, dict] = {}
    for m in pat.finditer(html):
        sid = m.group(1)
        if sid not in seen:
            seen[sid] = {"id": int(sid), "name": m.group(2).strip(), "level": int(m.group(3))}
    # fallback: bare anchors when the level column is missing
    if not seen:
        for sid in dict.fromkeys(re.findall(r"技能:(\d{4,5})", html)):
            seen[sid] = {"id": int(sid), "name": "", "level": 0}
    out = list(seen.values())
    if out:                      # never cache an empty result: a network blip
        _store(key, out)         # would otherwise poison every later run
    return out
