"""Stage orchestration: one pet, one workspace, resumable stages.

Every stage writes its artefacts into <workspace>/<slug>/ and returns paths, so
a stage can be re-run alone (e.g. after editing plan.json) without redoing the
expensive SWF export.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import analyze, build, config, extract, fx, install, plan as plan_mod
from . import preview, resolve, sources, swf, verify


def slug_for(name: str, pid: int) -> str:
    return install.slugify(name, pid)


@dataclass
class Job:
    query: str
    workdir: Path
    pid: int = 0
    name: str = ""
    slug: str = ""
    stages: dict = field(default_factory=dict)
    log: list[str] = field(default_factory=list)

    def say(self, msg: str) -> None:
        self.log.append(msg)

    @property
    def paths(self) -> dict:
        w = self.workdir
        return {
            "swf": w / f"pet{self.pid}.swf",
            "exp": w / "exp",
            "profiles": w / "profiles.json",
            "contact": w / "contact.png",
            "plan": w / "plan.json",
            "native": w / "frames_native",
            "dedup": w / "frames_dedup",
            "base": w / "build_base",
            "skills": w / "skills",
            "fx_root": w / "skills" / "fx",
            "effects": w / "effects.json",
            "recipe": w / "recipe.json",
            "final": w / "build_fx",
            "preview": w / "preview.png",
            "true": w / "true_scale.png",
            "report": w / "report.json",
        }


def new_job(query: str, workdir: Path | None = None) -> Job:
    """Resolve the query to a pet id and prepare the workspace."""
    info = resolve.resolve(query)
    pid, name = info["id"], info["name"]
    slug = slug_for(name, pid)
    wd = Path(workdir) if workdir else config.workspace() / slug
    wd.mkdir(parents=True, exist_ok=True)
    job = Job(query=query, workdir=wd, pid=pid, name=name, slug=slug)
    job.say(f"解析：{query} → {name}（id {pid}，来源 {info['source']}）")
    return job


# ------------------------------------------------------------- stages ----
def stage_fetch(job: Job) -> dict:
    got = sources.fetch_pet(job.pid, job.workdir)
    job.say(f"素材：{got['source']}  {got['size']:,} B  md5 {got['md5']}")
    return got


def stage_export(job: Job, progress=None) -> list[str]:
    """Export every sprite group to PNG frames (resumable, skippable).

    A marker `<exp>/.export.ok` holds the swf's size+mtime: when it matches, the
    export is already done and ffdec is not run again (a 233-group pet takes
    >10 min). An interrupted run (timeout, closed window) leaves no marker, so
    the next run resumes — existing frames are kept, only truncated/missing
    ones are written again.
    """
    import os
    import threading

    p = job.paths
    exp, swf_path = p["exp"], p["swf"]
    st = swf_path.stat()
    stamp = f"{st.st_size} {st.st_mtime_ns}"
    mark = exp / ".export.ok"
    if mark.exists():
        try:
            if mark.read_text(encoding="utf-8").strip() == stamp:
                groups = sorted(d.name for d in exp.iterdir() if d.is_dir())
                if groups:
                    job.say(f"导出 {len(groups)} 个动画组（已导出过，跳过 ffdec）")
                    return groups
        except OSError:
            pass

    stop = threading.Event()
    import time as _time
    t_start = _time.time()

    def tick() -> None:
        # ffdec rewrites existing frames in place, so the file COUNT stays flat;
        # count what was written since we started instead.
        while not stop.wait(10):
            try:
                total = written = 0
                last = ""
                for d in exp.iterdir():
                    if not d.is_dir():
                        continue
                    for f in d.iterdir():
                        total += 1
                        if f.stat().st_mtime >= t_start:
                            written += 1
                            last = d.name
            except OSError:
                continue
            msg = f"导出中… {written}/{total} 帧已重写（当前组 {last}）"
            job.say(msg)
            if progress:
                progress(msg)

    t = threading.Thread(target=tick, daemon=True)
    t.start()
    try:
        groups = swf.export_sprites(swf_path, exp)
    finally:
        stop.set()
    mark.write_text(stamp, encoding="utf-8")
    job.say(f"导出 {len(groups)} 个动画组")
    return groups


def stage_analyze(job: Job) -> list[analyze.Group]:
    p = job.paths
    # self-heal: a half-written frame (died mid-export) makes PIL blow up later
    bad = swf.broken_pngs(p["exp"])
    if bad:
        names = sorted({b.parent.name for b in bad})
        job.say(f"发现 {len(bad)} 个半截帧（{', '.join(names[:3])}…）→ 重导这几组")
        for n in names:
            shutil.rmtree(p["exp"] / n, ignore_errors=True)
        swf.export_sprite_dirs(p["swf"], p["exp"], names)
        still = swf.broken_pngs(p["exp"])
        if still:
            raise RuntimeError("重导后仍有半截帧：" + ", ".join(str(x.name) for x in still[:5]))
    groups = analyze.profile(p["exp"])
    p["profiles"].write_text(
        json.dumps([g.to_dict() for g in groups], ensure_ascii=False, indent=2),
        encoding="utf-8")
    analyze.contact_sheet(p["exp"], p["contact"], groups)
    usable = [g for g in groups if g.usable]
    job.say(f"分组画像：{len(groups)} 组，其中 {len(usable)} 组可用；联系表 {p['contact'].name}")
    return groups


def stage_plan(job: Job, groups: list[analyze.Group] | None = None) -> dict:
    p = job.paths
    if groups is None:
        groups = analyze.profile(p["exp"])
    auto = plan_mod.auto_plan(groups, job.pid)
    plan_mod.save(auto, p["plan"])
    for line in plan_mod.explain(auto, groups):
        job.say("  " + line)
    return auto


def stage_extract(job: Job, plan: dict | None = None) -> dict:
    p = job.paths
    plan = plan or plan_mod.load(p["plan"])
    problems = plan_mod.validate(plan, p["exp"])
    if problems:
        raise ValueError("方案有问题：\n" + "\n".join(problems))
    rep = extract.extract(p["exp"], plan, p["native"])
    ded = extract.dedup(p["native"], p["dedup"])
    job.say(f"抽帧 {rep}；去重后 {ded}")
    return {"extract": rep, "dedup": ded}


def stage_build(job: Job, flip: bool = True, jump_scale: float = 0.85) -> Path:
    p = job.paths
    sheet = build.build(p["dedup"], p["base"], job.slug, job.name,
                        f"赛尔号 {job.pid} {job.name}", flip=flip, jump_scale=jump_scale)
    job.say(f"纯角色图集：{sheet}")
    return sheet


SKILL_TAIL = 10          # 取技能栏靠后的 10 个（靠前的是拍打/鸣叫这类通用填充技能）
EVO_TAIL = 6             # 每个进化形态取最后 6 个技能
EVO_BUDGET = 18          # 进化型合计最多 18 个（再多就太慢）


def stage_fx(job: Job, skill_limit: int = SKILL_TAIL, progress=None) -> dict:
    """Fetch the pet's own skills, screen them, and write an editable recipe.

    Only the LAST `skill_limit` skills of the skill bar are used: the early
    ones are generic filler shared by most pets, the late ones are the pet's
    signature effects.
    """
    p = job.paths
    skills = resolve.skills(job.pid)
    picked = skills[-skill_limit:] if len(skills) > skill_limit else skills
    job.say(f"BWIKI 技能表 {len(skills)} 个 → 取靠后的 {len(picked)} 个："
            + "、".join(f"{s['id']} {s.get('name', '')}" for s in picked))

    def cb(msg: str, frac: float) -> None:
        job.say(msg)
        if progress:
            progress(msg, frac)

    effects = fx.fetch_skills(job.pid, picked, p["skills"], progress=cb)
    # 进化型的后段技能也算可用特效来源：烈火猴(8) 自己的技能大多是小心跳，
    # 烈焰猩猩(9) 才有大威力招式；雷伊(70) 的 雷神天明闪/极光刃 在 雷神·雷伊(2887)。
    # 从最终形态往前取，每个形态拿最后 EVO_TAIL 个，总数不超过 EVO_BUDGET。
    chain = resolve.evolution_chain(job.pid)
    later = [c for c in chain if c["id"] != job.pid][::-1]
    seen_ids = {str(s["id"]) for s in picked}
    budget = EVO_BUDGET
    for form in later:
        if budget <= 0:
            break
        form_skills = resolve.skills(form["id"])
        take = [s for s in form_skills[-EVO_TAIL:] if str(s["id"]) not in seen_ids]
        take = take[-budget:]
        if not take:
            continue
        label = f"{form['id']} {form.get('name') or ''}".strip()
        job.say(f"借用进化型 {label} 的后段技能 {len(take)} 个："
                + "、".join(f"{s['id']} {s.get('name', '')}" for s in take))
        extra = fx.fetch_skills(form["id"], take, p["skills"], progress=cb,
                                origin=label,
                                exclude=tuple(seen_ids))
        seen_ids |= {str(s["id"]) for s in take}
        budget -= len(take)
        effects += extra
    p["effects"].write_text(json.dumps(effects, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    recipe = fx.auto_recipe(effects, base_sheet=p["base"] / "spritesheet.webp")
    fx.save_recipe(recipe, p["recipe"])
    job.say(f"可用特效 {len(effects)} 个；recipe 已生成（可改）")
    return {"skills": len(skills), "picked": [s["id"] for s in picked],
            "effects": effects, "recipe": recipe}


def stage_paint(job: Job, recipe: dict | None = None) -> Path:
    p = job.paths
    recipe = recipe or json.loads(p["recipe"].read_text(encoding="utf-8"))
    sheet = fx.apply(p["base"] / "spritesheet.webp", recipe, p["fx_root"], p["final"])
    job.say(f"特效合成：{sheet}")
    return sheet


def stage_verify(job: Job) -> dict:
    p = job.paths
    base = p["base"] / "spritesheet.webp"
    final = p["final"] / "spritesheet.webp"
    rep = verify.run(base, final if final.exists() else base)
    p["report"].write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    job.say(verify.format_report(rep))
    return rep


def stage_preview(job: Job) -> list[Path]:
    p = job.paths
    final = p["final"] / "spritesheet.webp"
    sheet = final if final.exists() else p["base"] / "spritesheet.webp"
    out = [preview.labelled_sheet(sheet, p["preview"])]
    out += preview.true_scale(sheet, p["true"], gif_prefix=job.workdir / "true")
    (p["final"] if final.exists() else p["base"]).mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copyfile(p["preview"], (p["final"] if final.exists() else p["base"]) / "preview.png")
    job.say(f"预览：{p['preview'].name} / {p['true'].name}")
    return out


def stage_install(job: Job, select: bool = False) -> dict:
    p = job.paths
    src = p["final"] if (p["final"] / "spritesheet.webp").exists() else p["base"]
    out = install.install(src, job.slug, job.name, f"赛尔号 {job.pid} {job.name}",
                          select=select)
    job.say(f"安装：{out['dir']}" + (f"（备份 {out['backup']}）" if out["backup"] else ""))
    if out["message"]:
        job.say(out["message"])
    return out


def run_all(query: str, workdir: Path | None = None, progress=None,
            with_fx: bool = True, install_it: bool = False, select: bool = False) -> Job:
    """Full pipeline, stopping at install only when asked."""
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    job = new_job(query, workdir)
    job.log.clear()
    if not with_fx:
        # a stale build_fx from an earlier run would otherwise be previewed and
        # verified against the fresh base, showing effects that were never asked for
        shutil.rmtree(job.paths["final"], ignore_errors=True)
    stage_fetch(job); say(job.log[-1])
    stage_export(job); say(job.log[-1])
    groups = stage_analyze(job); say(job.log[-1])
    stage_plan(job, groups)
    for line in job.log[-6:]:
        say(line)
    stage_extract(job); say(job.log[-1])
    stage_build(job); say(job.log[-1])
    if with_fx:
        stage_fx(job)
        for line in job.log[-2:]:
            say(line)
        stage_paint(job); say(job.log[-1])
    rep = stage_verify(job); say(verify.format_report(rep))
    stage_preview(job); say(job.log[-1])
    if install_it:
        stage_install(job, select=select); say(job.log[-1])
    return job
