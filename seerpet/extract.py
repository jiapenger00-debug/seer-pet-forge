"""Copy the planned frame windows out of the export and drop held frames.

Seer battle SWFs repeat the same drawing on consecutive frames, so an evenly
sampled 6-frame row can end up with two identical cells and visibly stutter.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from .analyze import frames_of


def _resolve(exp: Path, prefix: str) -> Path:
    hits = [p for p in exp.iterdir() if p.is_dir() and p.name.startswith(prefix)]
    if not hits:
        raise FileNotFoundError(f"{exp} 下没有名为 {prefix} 的动画组")
    return hits[0]


def extract(exp: Path, plan: dict, out: Path) -> dict:
    """Write <out>/<state>/NNN.png for every planned state.

    Returns {state: frame_count}.
    """
    exp, out = Path(exp), Path(out)
    if out.exists():
        shutil.rmtree(out)
    report = {}
    for state, (prefix, start, stop) in plan.items():
        d = _resolve(exp, prefix)
        fs = frames_of(d)
        sel = fs[start:stop] if stop is not None else fs[start:]
        if not sel:
            raise ValueError(f"{state}: {prefix}[{start}:{stop}] 取不到帧")
        target = out / state
        target.mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(sel):
            shutil.copyfile(f, target / f"{i:03d}.png")
        report[state] = len(sel)
    return report


def dedup(src: Path, dst: Path, thresh: int = 8) -> dict:
    """Drop consecutive duplicate frames. Returns {state: (in, kept, dropped)}."""
    src, dst = Path(src), Path(dst)
    if dst.exists():
        shutil.rmtree(dst)
    report = {}
    for d in sorted(p for p in src.iterdir() if p.is_dir()):
        fs = sorted(d.glob("*.png"))
        o = dst / d.name
        o.mkdir(parents=True, exist_ok=True)
        prev = None
        kept = dropped = 0
        for f in fs:
            a = np.array(Image.open(f).convert("RGBA")).astype(int)
            if (prev is not None and prev.shape == a.shape
                    and int((np.abs(prev - a).max(axis=2) > thresh).sum()) == 0):
                dropped += 1
                continue
            shutil.copyfile(f, o / f"{kept:03d}.png")
            kept += 1
            prev = a
        report[d.name] = (len(fs), kept, dropped)
    return report
