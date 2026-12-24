"""JPEXS ffdec wrapper.

ffdec is a Java program; the bundled jlink JRE (see tools/build_jre.py) must
include java.compiler or it dies with
`NoClassDefFoundError: javax/tools/JavaFileManager`.

ffdec only accepts ASCII paths, so callers must hand it ASCII in/out dirs.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import config


class FfdecMissing(RuntimeError):
    pass


def available() -> tuple[bool, str]:
    java, jar = config.java_exe(), config.ffdec_jar()
    if not java:
        return False, "找不到 java.exe（跑 python tools/build_jre.py 生成内嵌 JRE）"
    if not jar:
        return False, "找不到 ffdec.jar"
    return True, f"{java} + {jar}"


def _no_window() -> dict:
    """Keep child consoles off screen.

    Without this, every ffdec call pops a black console window — users read
    that as "the app hung" while it is actually working.
    """
    if sys.platform == "win32":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def _run(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    java, jar = config.java_exe(), config.ffdec_jar()
    if not java or not jar:
        raise FfdecMissing(available()[1])
    cmd = [str(java), "-jar", str(jar), *args]
    # ffdec writes its console output in the Windows ANSI codepage (GBK on a
    # zh-CN machine), so decoding as strict UTF-8 kills the reader thread.
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace", **_no_window())


def export_sprites(swf: Path, outdir: Path, timeout: int = 600) -> list[str]:
    """Export every sprite of `swf` as PNG frame sequences into `outdir`.

    Returns the sorted sprite directory names. A large pet (2000, 159 groups,
    328 MB) takes a while, hence the generous default timeout.
    """
    swf, outdir = Path(swf), Path(outdir)
    if not swf.exists():
        raise FileNotFoundError(swf)
    outdir.mkdir(parents=True, exist_ok=True)
    p = _run(["-export", "sprite", str(outdir), str(swf)], timeout)
    groups = sorted(d.name for d in outdir.iterdir() if d.is_dir())
    if not groups:
        tail = (p.stderr or p.stdout or "")[-800:]
        raise RuntimeError(f"ffdec 没导出任何 sprite：\n{tail}")
    return groups


def export_sprite_dirs(swf: Path, outdir: Path, names: list[str],
                       timeout: int = 600) -> list[str]:
    """Export only the named sprite definitions (much faster for skill SWFs).

    `names` are ffdec sprite ids like "DefineSprite_38_skill".
    """
    swf, outdir = Path(swf), Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    args = ["-export", "sprite", str(outdir), str(swf)]
    for n in names:
        args.extend(["-select", n])
    p = _run(args, timeout)
    groups = sorted(d.name for d in outdir.iterdir() if d.is_dir())
    if not groups:
        tail = (p.stderr or p.stdout or "")[-800:]
        raise RuntimeError(f"ffdec 选择导出失败：\n{tail}")
    return groups
