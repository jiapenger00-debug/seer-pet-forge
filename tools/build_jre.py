"""Build the bundled runtime: a jlink-minimal JRE + ffdec.jar under tools/.

Why not ship a JDK: the full JDK is 330 MB. jlink with only the modules ffdec
actually touches gives ~50 MB. The module list is not guesswork — dropping
`java.compiler` makes ffdec die with
`NoClassDefFoundError: javax/tools/JavaFileManager`, so it is pinned in
seerpet.config.JRE_MODULES.

    python tools/build_jre.py [--jdk PATH] [--ffdec PATH]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from seerpet.config import JRE_MODULES  # noqa: E402

TOOLS = ROOT / "tools"
# only well-known JDK install roots — no machine-specific paths
JDK_CANDIDATES = [
    Path("C:/Program Files/Java"),
    Path("/usr/lib/jvm"),
    Path("/Library/Java/JavaVirtualMachines"),
]
# ffdec is NOT a single jar: it needs lib/ (20 MB of dependency jars, including
# ffdec_lib.jar) and flashlib/ next to it. Copying only ffdec.jar gives
# NoClassDefFoundError com/jpexs/decompiler/flash/timeline/Timelined.
FFDEC_KEEP = {"ffdec.jar", "lib", "flashlib", "license.txt"}


def find_jdk(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if (p / "bin" / "jlink.exe").exists() or (p / "bin" / "jlink").exists() else None
    for env in ("JDK_HOME", "JAVA_HOME"):
        v = __import__("os").environ.get(env)
        if v:
            p = Path(v)
            if (p / "bin" / "jlink.exe").exists() or (p / "bin" / "jlink").exists():
                return p
    for cand in JDK_CANDIDATES:
        if (cand / "bin" / "jlink.exe").exists() or (cand / "bin" / "jlink").exists():
            return cand
        if cand.is_dir():                      # a JDK root holding several versions
            hits = sorted(cand.glob("*/bin/jlink.exe")) + sorted(cand.glob("*/bin/jlink"))
            if hits:
                return hits[-1].parent.parent
    return None


def find_ffdec(explicit: str | None) -> Path | None:
    """Return the ffdec *directory* (jar + lib/ + flashlib/).

    `python -m seerpet setup` already puts one in tools/ffdec; --ffdec or
    $SEERPET_FFDEC point elsewhere.
    """
    if explicit:
        p = Path(explicit)
        if (p / "ffdec.jar").exists():
            return p
        if p.name == "ffdec.jar" and p.parent.exists():
            return p.parent
    from seerpet import config                     # config already knows the env var
    return config.ffdec_dir()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jdk")
    ap.add_argument("--ffdec")
    args = ap.parse_args()

    jdk = find_jdk(args.jdk)
    if not jdk:
        print("✗ 找不到 JDK（用 --jdk 指定，或设 JDK_HOME）", file=sys.stderr)
        return 1
    jlink = jdk / "bin" / ("jlink.exe" if sys.platform == "win32" else "jlink")

    jar = find_ffdec(args.ffdec)
    if not jar:
        print("✗ 找不到 ffdec 目录（用 --ffdec 指定，或从 "
              "https://github.com/jindrapetrik/jpexs-decompiler/releases 下载解压）",
              file=sys.stderr)
        return 1

    out = TOOLS / "jre"
    if out.exists():
        shutil.rmtree(out)
    TOOLS.mkdir(parents=True, exist_ok=True)
    cmd = [str(jlink), "--add-modules", ",".join(JRE_MODULES),
           "--strip-debug", "--no-header-files", "--no-man-pages",
           "--compress=zip-6", "--output", str(out)]
    print("jlink:", " ".join(cmd))
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0 or not out.exists():
        print("✗ jlink 失败：\n" + (p.stderr or p.stdout), file=sys.stderr)
        return 1

    dest_ffdec = TOOLS / "ffdec"
    if dest_ffdec.exists():
        shutil.rmtree(dest_ffdec)
    dest_ffdec.mkdir(parents=True, exist_ok=True)
    for name in FFDEC_KEEP:
        src = jar / name
        if not src.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, dest_ffdec / name)
        else:
            shutil.copyfile(src, dest_ffdec / name)
    java = out / "bin" / ("java.exe" if sys.platform == "win32" else "java")
    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"✓ JRE {size / 1e6:.0f} MB → {out}")
    print(f"✓ ffdec → {dest_ffdec}")

    # smoke test: the JRE must actually run ffdec, not just exist. ffdec has no
    # -version flag, so probe with -help and look for a classpath failure.
    probe = subprocess.run([str(java), "-jar", str(dest_ffdec / "ffdec.jar"), "-help"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=120)
    blob = (probe.stdout or "") + (probe.stderr or "")
    if "NoClassDefFoundError" in blob or "ClassNotFoundException" in blob:
        print("✗ 内嵌 JRE 跑不动 ffdec：\n" + blob[-800:], file=sys.stderr)
        return 1
    print("✓ 内嵌 JRE + ffdec 冒烟通过（无类缺失）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
