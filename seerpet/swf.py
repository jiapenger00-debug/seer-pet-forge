"""JPEXS ffdec wrapper.

ffdec is a Java program; the bundled jlink JRE (see tools/build_jre.py) must
include java.compiler or it dies with
`NoClassDefFoundError: javax/tools/JavaFileManager`.

ffdec only accepts ASCII paths, so callers must hand it ASCII in/out dirs.
"""
from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from . import config

# ffdec (java) children currently running. On Windows a child outlives its
# parent, so closing the app mid-build used to leave a java.exe behind that
# kept the whole install dir locked (the next rename/copy fails with WinError 32).
_CHILDREN: set = set()
_LOCK = threading.Lock()


def kill_children() -> None:
    """Terminate any ffdec child still alive (called on exit)."""
    with _LOCK:
        kids = list(_CHILDREN)
    for p in kids:
        try:
            if p.poll() is None:
                p.terminate()
        except Exception:
            pass
    for p in kids:
        try:
            p.wait(timeout=3)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    with _LOCK:
        _CHILDREN.clear()


atexit.register(kill_children)


def kill_stale_children() -> int:
    """Kill ffdec/java processes of OURS whose parent is already gone.

    A force-killed or crashed run leaves such orphans behind (atexit never ran);
    they keep the install dir locked. Best effort, Windows only, never raises.
    """
    if sys.platform != "win32":
        return 0
    jre = config.BUNDLED_TOOLS / "jre"
    if not jre.exists():
        return 0
    ps = (
        "$jre='" + str(jre).replace("'", "''") + "'; "
        "$k=0; "
        "Get-CimInstance Win32_Process -Filter \"Name='java.exe'\" | "
        "Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($jre) } | "
        "ForEach-Object { "
        "  if (-not (Get-Process -Id $_.ParentProcessId -ErrorAction SilentlyContinue)) { "
        "    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $k++ } }; "
        "Write-Output $k"
    )
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=25, **_no_window())
        return int((out.stdout or "0").strip().splitlines()[-1] or 0)
    except Exception:
        return 0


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
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace", **_no_window())
    with _LOCK:
        _CHILDREN.add(p)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        raise TimeoutError(f"ffdec {timeout}s 内没跑完（{args[1] if len(args) > 1 else args}）：图太大/帧太多，可调大 swf.export_sprites 的 timeout") from None
    finally:
        with _LOCK:
            _CHILDREN.discard(p)
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def broken_pngs(root: Path) -> list[Path]:
    """PNGs that were not written to the end (no IEND trailer).

    ffdec leaves half-written frames behind when it dies mid-export; PIL then
    fails with "image file is truncated" somewhere far away (contact sheet).
    """
    bad: list[Path] = []
    for f in sorted(Path(root).rglob("*.png")):
        try:
            with open(f, "rb") as fh:
                fh.seek(-12, os.SEEK_END)
                tail = fh.read(12)
        except OSError:
            tail = b""
        if b"IEND" not in tail:
            bad.append(f)
    return bad


def export_sprites(swf: Path, outdir: Path, timeout: int = 1800,
                   resume: bool = True) -> list[str]:
    """Export every sprite of `swf` as PNG frame sequences into `outdir`.

    Returns the sorted sprite directory names. Big pets take a while: 2000 is
    159 groups / 328 MB, 圣灵谱尼 233 groups with ~1 MB frames (over 1200 frames)
    and needs >10 min at ~2 PNG/s — hence the 30 min default timeout.

    Resumable: with `resume=True` (default) an existing `outdir` is kept — only
    frames missing or truncated (no IEND) are written again, so a run killed by
    timeout / closed window picks up where it stopped instead of starting over.
    `resume=False` wipes the dir (fresh start). After the export every PNG is
    checked; groups holding a broken frame are deleted and re-exported once, a
    second failure raises with the file names.
    """
    swf, outdir = Path(swf), Path(outdir)
    if not swf.exists():
        raise FileNotFoundError(swf)
    if outdir.exists() and not resume:
        shutil.rmtree(outdir, ignore_errors=True)
    outdir.mkdir(parents=True, exist_ok=True)
    if resume and outdir.exists():
        # a half-written frame blocks ffdec from rewriting it → drop them first
        for b in broken_pngs(outdir):
            try:
                b.unlink()
            except OSError:
                pass
    p = _run(["-export", "sprite", str(outdir), str(swf)], timeout)
    groups = sorted(d.name for d in outdir.iterdir() if d.is_dir())
    if not groups:
        tail = (p.stderr or p.stdout or "")[-800:]
        raise RuntimeError(f"ffdec 没导出任何 sprite：\n{tail}")
    bad = broken_pngs(outdir)
    if bad:
        names = sorted({b.parent.name for b in bad})
        for n in names:
            shutil.rmtree(outdir / n, ignore_errors=True)
        export_sprite_dirs(swf, outdir, names, timeout)
        still = broken_pngs(outdir)
        if still:
            raise RuntimeError(
                f"ffdec 导出的 PNG 有 {len(still)} 个不完整（重导后仍坏）："
                + ", ".join(str(x.relative_to(outdir)) for x in still[:6]))
    return groups


def export_sprite_dirs(swf: Path, outdir: Path, names: list[str],
                       timeout: int = 900) -> list[str]:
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
