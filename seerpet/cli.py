"""Command line entry point.

    python -m seerpet make 2000            # 全流程，停在预览
    python -m seerpet make 索伦森 --install # 装进 Hermes 并激活
    python -m seerpet plan 2000            # 只看自动选组方案
    python -m seerpet verify <workdir>     # 重新验收
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import config, install, pipeline, plan as plan_mod, resolve, verify


def _say(msg: str) -> None:
    print(msg, flush=True)


def cmd_resolve(args) -> int:
    info = resolve.resolve(args.query)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_skills(args) -> int:
    for s in resolve.skills(int(args.query)):
        print(f"{s['id']:>6}  lv{s['level']:<3} {s['name']}")
    return 0


def cmd_make(args) -> int:
    job = pipeline.run_all(args.query, workdir=Path(args.workdir) if args.workdir else None,
                           progress=_say, with_fx=not args.no_fx,
                           install_it=args.install, select=args.select)
    print(f"\n工作目录：{job.workdir}")
    print(f"方案可改：{job.paths['plan']}   特效可改：{job.paths['recipe']}")
    return 0


def cmd_analyze(args) -> int:
    job = pipeline.new_job(args.query)
    pipeline.stage_fetch(job)
    pipeline.stage_export(job)
    groups = pipeline.stage_analyze(job)
    for g in groups:
        mark = "✓" if g.usable else "✗"
        print(f"{mark} {g.name:48s} frames={g.frames:4d} "
              f"bbox={g.median_w}x{g.median_h} IoU={g.full_body:.2f} {g.why}")
    print(f"\n联系表：{job.paths['contact']}")
    return 0


def cmd_plan(args) -> int:
    job = pipeline.new_job(args.query)
    pipeline.stage_fetch(job)
    pipeline.stage_export(job)
    groups = pipeline.stage_analyze(job)
    p = pipeline.stage_plan(job, groups)
    print(json.dumps(p, ensure_ascii=False, indent=2))
    print("\n".join(plan_mod.explain(p, groups)))
    return 0


def cmd_verify(args) -> int:
    w = Path(args.workdir)
    base = w / "build_base" / "spritesheet.webp"
    final = w / "build_fx" / "spritesheet.webp"
    rep = verify.run(base, final if final.exists() else base)
    print(verify.format_report(rep))
    return 0 if rep["ok"] else 1


def cmd_install(args) -> int:
    job = pipeline.new_job(args.query)
    out = pipeline.stage_install(job, select=args.select)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_ui(args) -> int:
    from .ui import main as ui_main
    return ui_main()


def cmd_doctor(args) -> int:
    from seerpet import swf
    ok, msg = swf.available()
    print(f"ffdec: {'✓' if ok else '✗'} {msg}")
    if not ok:
        print("    → 跑 python -m seerpet setup 自动下载 FFDec + JRE")
    print(f"资源包: {config.resource_root() or '未设置 SEERPET_RESOURCE（走线上镜像）'}")
    print(f"Hermes: {config.hermes_home()}")
    print(f"已装桌宠: {len(install.installed())} 只")
    print(install.doctor())
    return 0


def cmd_setup(args) -> int:
    from . import deps
    return deps.ensure(force=args.force)


def cmd_ai(args) -> int:
    """AI 精修：让大模型重写 recipe.json，再重画+验收+出预览。"""
    from . import ai
    if args.key or args.base or args.model:
        s = ai.save_settings(args.base or "", args.model or "", args.key or "")
        print(f"已保存 AI 设置：{s['base_url']} · {s['model']} · key {'✓' if s.get('api_key') else '✗'}")
    job = pipeline.new_job(args.query)
    out = ai.polish(job, progress=lambda m, f=0: _say(m))
    print(f"AI 给出 {len(out['recipe'])} 行 recipe")
    for n in out.get("notes", []):
        print("  注意:", n)
    pipeline.stage_paint(job); print(job.log[-1])
    rep = pipeline.stage_verify(job)
    print(verify.format_report(rep))
    pipeline.stage_preview(job); print(job.log[-1])
    return 0 if rep.get("ok") else 1


def main(argv=None) -> int:
    # A frozen exe on a zh-CN machine writes to a GBK console, where "✓" and
    # Chinese text blow up with UnicodeEncodeError. Force UTF-8 with replacement.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="seerpet", description="赛尔号精灵 → Hermes 桌宠")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("make", help="端到端制作")
    s.add_argument("query")
    s.add_argument("--no-fx", action="store_true", help="不加技能特效")
    s.add_argument("--install", action="store_true", help="装进 Hermes")
    s.add_argument("--select", action="store_true", help="安装后立即激活")
    s.add_argument("--workdir")
    s.set_defaults(func=cmd_make)

    s = sub.add_parser("resolve", help="名字 → id")
    s.add_argument("query")
    s.set_defaults(func=cmd_resolve)

    s = sub.add_parser("skills", help="列出某只精灵的技能")
    s.add_argument("query")
    s.set_defaults(func=cmd_skills)

    s = sub.add_parser("analyze", help="导出并画像所有动画组")
    s.add_argument("query")
    s.set_defaults(func=cmd_analyze)

    s = sub.add_parser("plan", help="只生成方案")
    s.add_argument("query")
    s.set_defaults(func=cmd_plan)

    s = sub.add_parser("verify", help="重新验收一个工作目录")
    s.add_argument("workdir")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("install", help="安装一个已构建的工作目录")
    s.add_argument("query")
    s.add_argument("--select", action="store_true")
    s.set_defaults(func=cmd_install)

    s = sub.add_parser("doctor", help="环境自检")
    s.set_defaults(func=cmd_doctor)

    s = sub.add_parser("setup", help="下载运行时依赖（FFDec + JRE）到 tools/")
    s.add_argument("--force", action="store_true", help="已存在也重新下载")
    s.set_defaults(func=cmd_setup)

    s = sub.add_parser("ui", help="打开图形界面")
    s.set_defaults(func=cmd_ui)

    s = sub.add_parser("ai", help="AI 精修：用大模型重写特效配方（需 API Key）")
    s.add_argument("query")
    s.add_argument("--base", help="OpenAI 兼容的 base url，如 https://api.deepseek.com")
    s.add_argument("--model", help="模型名，如 deepseek-chat")
    s.add_argument("--key", help="API Key（只保存在本地 ai.json，不进仓库）")
    s.set_defaults(func=cmd_ai)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except Exception as exc:
        print(f"✗ {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
