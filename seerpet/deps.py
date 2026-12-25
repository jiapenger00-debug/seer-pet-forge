"""Download the runtime dependencies (FFDec + a Java runtime) into tools/.

A fresh clone has neither: `tools/jre/` and `tools/ffdec/` are git-ignored
because they are ~77 MB of binaries. This module fetches them, so a newcomer
only needs::

    pip install -r requirements.txt
    python -m seerpet setup
    python -m seerpet make 2000

Nothing here is tied to one machine — everything lands under
config.BUNDLED_TOOLS, the same folder a frozen exe reads, and the same folder
`tools/build_jre.py` writes when you build the bundle yourself.
"""
from __future__ import annotations

import json
import platform
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from . import config

FFDEC_API = "https://api.github.com/repos/jindrapetrik/jpexs-decompiler/releases/latest"
FFDEC_PAGE = "https://github.com/jindrapetrik/jpexs-decompiler/releases"
# Adoptium: latest Temurin 21 JRE; the endpoint 302-redirects to a GitHub asset.
JRE_URL = ("https://api.adoptium.net/v3/binary/latest/21/ga/{os}/{arch}"
           "/jre/hotspot/normal/eclipse")

JRE_SIZE_HINT = "≈ 45 MB"
FFDEC_SIZE_HINT = "≈ 25 MB"


def _open(url: str, timeout: int = 60):
    req = urllib.request.Request(url, headers={"User-Agent": config.UA})
    return urllib.request.urlopen(req, timeout=timeout)


def _download(url: str, dest: Path, label: str) -> Path:
    """Stream `url` to `dest`, printing a progress line every ~10 %."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _open(url) as r, dest.open("wb") as fh:
        total = int(r.headers.get("Content-Length") or 0)
        got, shown = 0, -1
        while True:
            chunk = r.read(1 << 18)
            if not chunk:
                break
            fh.write(chunk)
            got += len(chunk)
            pct = (got * 100 // total) if total else 0
            if total and pct // 10 != shown // 10:
                shown = pct
                print(f"  {label} {pct:3d}%  {got / 1e6:5.1f}/{total / 1e6:.1f} MB", flush=True)
    if dest.stat().st_size < 100_000:
        raise RuntimeError(f"{label} 下载不完整（{dest.stat().st_size} B）")
    return dest


def _unzip_flatten(zip_path: Path, dest: Path, marker: str) -> None:
    """Extract `zip_path` into `dest`, stripping the archive's top folder.

    `marker` ("ffdec.jar", "bin/java.exe") locates the archive's real root:
    everything in front of it is the folder to strip, so results do not
    depend on the release's inner folder name (ffdec_21.0.0/, jdk-21.0.5-jre/).
    """
    with zipfile.ZipFile(zip_path) as z:
        names = [n.replace("\\", "/") for n in z.namelist()]
        hit = next((n for n in names if n.endswith(marker)), None)
        if not hit:
            raise RuntimeError(f"压缩包里找不到 {marker}（下载内容可能不是预期包）")
        prefix = hit[: len(hit) - len(marker)]
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        for n in names:
            if not n.startswith(prefix):
                continue
            rel = n[len(prefix):]
            if not rel or rel.endswith("/"):
                continue
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, out.open("wb") as dst:
                shutil.copyfileobj(src, dst)


def install_ffdec(force: bool = False, target: Path | None = None) -> Path:
    """Fetch the latest FFDec release zip and unpack it to tools/ffdec/."""
    target = target or (config.BUNDLED_TOOLS / "ffdec")
    if not force and (target / "ffdec.jar").exists() and (target / "lib").is_dir():
        print(f"✓ ffdec 已就位：{target}")
        return target
    print(f"→ 查询 FFDec 最新版本 …  ({FFDEC_SIZE_HINT})")
    try:
        meta = json.loads(_open(FFDEC_API).read().decode("utf-8", "replace"))
    except Exception as exc:
        raise RuntimeError(
            f"连不上 GitHub API（{type(exc).__name__}: {exc}）。\n"
            f"  可以手动下载 {FFDEC_PAGE} 的 zip，解压到 {target}（要含 ffdec.jar + lib/ + flashlib/）") from exc
    url = next((a["browser_download_url"] for a in meta.get("assets", [])
                if a["name"].lower().endswith(".zip")), None)
    if not url:
        raise RuntimeError(f"FFDec release 里没有 zip 包，手动下载：{FFDEC_PAGE}")
    tag = meta.get("tag_name", "?")
    tmp = Path(tempfile.mkdtemp(prefix="seerpet_ffdec_"))
    try:
        zp = _download(url, tmp / "ffdec.zip", f"ffdec {tag}")
        _unzip_flatten(zp, target, "ffdec.jar")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not (target / "lib").is_dir():
        raise RuntimeError(f"ffdec 解压后缺 lib/：{target}")
    print(f"✓ ffdec {tag} → {target}")
    return target


def _jre_url() -> str | None:
    if sys.platform == "win32":
        return JRE_URL.format(os="windows", arch="x64")
    return None


def install_jre(force: bool = False, target: Path | None = None) -> Path:
    """Fetch a Temurin 21 JRE (zip) and unpack it to tools/jre/."""
    target = target or (config.BUNDLED_TOOLS / "jre")
    java = target / "bin" / ("java.exe" if sys.platform == "win32" else "java")
    if not force and java.exists():
        print(f"✓ JRE 已就位：{target}")
        return target
    url = _jre_url()
    if not url:
        raise RuntimeError(
            "自动装 JRE 目前只支持 Windows。其他系统请自行安装 Java 21，"
            "并设置 JAVA_HOME（或 SEERPET_JAVA 指向 java 可执行文件）。")
    print(f"→ 下载 Temurin 21 JRE …  ({JRE_SIZE_HINT})")
    tmp = Path(tempfile.mkdtemp(prefix="seerpet_jre_"))
    try:
        zp = _download(url, tmp / "jre.zip", "jre")
        _unzip_flatten(zp, target, "bin/java.exe")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not java.exists():
        raise RuntimeError(f"JRE 解压后没找到 {java}")
    print(f"✓ JRE → {target}")
    return target


def ensure(force: bool = False) -> int:
    """`python -m seerpet setup` — install what is missing, prove it works."""
    print(f"seerpet setup  ·  Python {platform.python_version()} / {sys.platform}")
    install_ffdec(force)
    install_jre(force)

    from . import swf
    ok, msg = swf.available()
    print(f"{'✓' if ok else '✗'} ffdec 可用：{msg}")
    if not ok:
        print("  → 依赖没装全，先解决上面的提示再试", file=sys.stderr)
        return 1
    print("✓ 依赖就绪。下一步：  python -m seerpet doctor  →  python -m seerpet make 2000")
    return 0
