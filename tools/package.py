"""Package the app as a Windows folder with an .exe launcher (PyInstaller, onedir).

onedir, not onefile: the bundled JRE + ffdec are ~77 MB, and a onefile build
would unpack all of that into a temp dir on every launch.

    python tools/package.py [--cli] [--clean]

`--cli` builds a console entry (seerpet.exe) instead of the GUI.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
DIST = ROOT / "dist"


def ensure_runtime() -> None:
    if not (TOOLS / "jre" / "bin" / "java.exe").exists() or not (TOOLS / "ffdec" / "ffdec.jar").exists():
        print("! 内嵌运行时缺失，先跑 python tools/build_jre.py")
        sys.exit(1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cli", action="store_true", help="打包命令行版")
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--dist", default=str(DIST), help="输出目录（默认 dist/）")
    args = ap.parse_args()
    dist = Path(args.dist)

    ensure_runtime()
    if args.clean:
        for d in (dist, ROOT / "build"):
            shutil.rmtree(d, ignore_errors=True)

    from PyInstaller.__main__ import run as pyinstaller_run

    entry = TOOLS / ("entry_cli.py" if args.cli else "entry_gui.py")
    name = "seerpet" if args.cli else "SeerPetForge"
    opts = [
        str(entry),
        "--name", name,
        "--noconfirm",
        "--onedir",
        "--distpath", str(dist),
        "--workpath", str(ROOT / "build"),
        "--specpath", str(ROOT / "build"),
        "--paths", str(ROOT),
        # bundled JRE + ffdec ship as data, resolved at runtime via config.py
        "--add-data", f"{TOOLS / 'jre'}{';' if sys.platform == 'win32' else ':'}tools/jre",
        "--add-data", f"{TOOLS / 'ffdec'}{';' if sys.platform == 'win32' else ':'}tools/ffdec",
        "--add-data", f"{ROOT / 'seerpet' / 'ui' / 'index.html'}"
                      f"{';' if sys.platform == 'win32' else ':'}seerpet/ui",
        # the AI-polish workflow prompt (a skill, shipped as data)
        "--add-data", f"{ROOT / 'seerpet' / 'skills'}"
                      f"{';' if sys.platform == 'win32' else ':'}seerpet/skills",
        "--collect-all", "webview",
        "--icon", str(ROOT / "assets" / "icon.ico"),
        "--hidden-import", "pypinyin",
        "--hidden-import", "seerpet",
        "--hidden-import", "seerpet.ui",
        "--hidden-import", "seerpet.ui.app",
    ]
    if not args.cli:
        opts.append("--windowed")
    print("pyinstaller", " ".join(opts))
    pyinstaller_run(opts)

    exe = dist / name / (f"{name}.exe" if sys.platform == "win32" else name)
    if not exe.exists():
        print("✗ 没生成 exe", file=sys.stderr)
        return 1
    size = sum(f.stat().st_size for f in exe.parent.rglob("*") if f.is_file())
    print(f"✓ {exe}  ({size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
