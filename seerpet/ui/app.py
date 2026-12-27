"""pywebview front end.

The pipeline runs on a worker thread and appends to a log list; the page polls
`poll()` for new lines. Everything the user can change (plan.json, recipe.json)
is edited in the page and written back through `apply_plan` / `apply_recipe`,
which re-runs only the stages that depend on it.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import threading
import traceback
from pathlib import Path

from .. import config, install, pipeline, plan as plan_mod, rotation, verify

_HTML = Path(__file__).with_name("index.html")


def _data_url(path: Path) -> str:
    if not path.exists():
        return ""
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


class Api:
    def __init__(self) -> None:
        self.job: pipeline.Job | None = None
        self.log: list[str] = []
        self.stage = "idle"
        self.done = False
        self.error = ""
        self.progress = 0.0
        self.label = ""
        self.busy = False      # 生成/合成/重画进行中：拒绝并发的安装或再开一单
        self._lock = threading.Lock()

    # ------------------------------------------------------------ helpers --
    def _say(self, msg: str) -> None:
        with self._lock:
            self.log.append(msg)

    def _mark(self, pct: float, label: str) -> None:
        with self._lock:
            self.progress, self.label = float(pct), label

    def _run(self, fn, *a, **kw):
        self.busy = True
        self.done = False
        self.error = ""
        try:
            fn(*a, **kw)
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            self._say("✗ " + self.error)
            self._say(traceback.format_exc(limit=3))
        finally:
            self.stage = "done" if not self.error else "error"
            self.done = True
            self.busy = False

    # --------------------------------------------------------------- api ---
    def start(self, query: str, with_fx: bool = True) -> dict:
        if not query.strip():
            return {"ok": False, "error": "先填名字或 id"}
        if self.busy:
            return {"ok": False, "error": "上一件事还在跑，等它完成"}
        with self._lock:
            self.log.clear()
        self.stage = "running"
        threading.Thread(
            target=self._run,
            args=(self._full, query, with_fx),
            daemon=True,
        ).start()
        return {"ok": True}

    def _full(self, query: str, with_fx: bool) -> None:
        self._mark(2, "解析名字")
        job = pipeline.new_job(query)
        self.job = job
        self._say(job.log[-1])
        if not with_fx:
            import shutil
            shutil.rmtree(job.paths["final"], ignore_errors=True)
        self._mark(6, "抓素材")
        pipeline.stage_fetch(job); self._say(job.log[-1])
        self._mark(12, "导出动画（ffdec）")
        pipeline.stage_export(job, progress=lambda m: (self._say(m), self._mark(15, m)))
        self._say(job.log[-1])
        self._mark(25, "分组画像")
        groups = pipeline.stage_analyze(job); self._say(job.log[-1])
        self._mark(35, "自动方案")
        pipeline.stage_plan(job, groups)
        for line in job.log[-6:]:
            self._say(line)
        self._mark(45, "抽帧去重")
        pipeline.stage_extract(job); self._say(job.log[-1])
        self._mark(55, "拼纯角色图集")
        pipeline.stage_build(job); self._say(job.log[-1])
        if with_fx:
            def fx_progress(msg: str, frac: float) -> None:
                self._say(msg)
                self._mark(55 + 30 * frac, msg)
            pipeline.stage_fx(job, progress=fx_progress)
            self._say(job.log[-1])
            self._mark(90, "合成特效")
            pipeline.stage_paint(job); self._say(job.log[-1])
        self._mark(95, "验收")
        rep = pipeline.stage_verify(job)
        self._say(verify.format_report(rep))
        self._mark(98, "出预览")
        pipeline.stage_preview(job); self._say(job.log[-1])
        self._mark(100, "完成")

    def poll(self) -> dict:
        with self._lock:
            lines = list(self.log)
            self.log.clear()
            progress, label = self.progress, self.label
        return {"stage": self.stage, "done": self.done, "error": self.error,
                "lines": lines, "progress": progress, "label": label}

    def state(self) -> dict:
        job = self.job
        if not job:
            return {"empty": True}
        p = job.paths
        groups = []
        try:
            profiles = json.loads(p["profiles"].read_text(encoding="utf-8"))
            groups = [{"name": g["name"], "frames": g["frames"], "usable": g["usable"],
                       "why": g["why"], "full_body": g["full_body"],
                       "scale_ratio": g["scale_ratio"]} for g in profiles]
        except (OSError, ValueError):
            pass
        plan = {}
        try:
            plan = json.loads(p["plan"].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        recipe = {}
        try:
            recipe = json.loads(p["recipe"].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        effects = []
        try:
            effects = json.loads(p["effects"].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        report = {}
        try:
            report = json.loads(p["report"].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        final = p["final"] / "spritesheet.webp"
        sheet = final if final.exists() else p["base"] / "spritesheet.webp"
        return {
            "empty": False, "pid": job.pid, "name": job.name, "slug": job.slug,
            "workdir": str(job.workdir),
            "groups": groups, "plan": plan, "recipe": recipe, "effects": effects,
            "report": report,
            "images": {
                "preview": _data_url(p["preview"]),
                "true": _data_url(p["true"]),
                "contact": _data_url(p["contact"]),
            },
            "has_fx": final.exists(),
            "installed": install.installed(),
            "active": _active_slug(),
        }

    def apply_plan(self, plan: dict) -> dict:
        """Save an edited plan, then re-extract, rebuild, verify, preview."""
        job = self.job
        if not job:
            return {"ok": False, "error": "还没有任务"}
        if self.busy:
            return {"ok": False, "error": "还在生成/合成，等完成再应用方案"}
        problems = plan_mod.validate(plan, job.paths["exp"])
        if problems:
            return {"ok": False, "error": "；".join(problems)}
        plan_mod.save(plan, job.paths["plan"])
        self.stage = "running"
        threading.Thread(target=self._run, args=(self._rebuild_from_plan, job, plan),
                         daemon=True).start()
        return {"ok": True}

    def _rebuild_from_plan(self, job, plan: dict) -> None:
        self._mark(45, "抽帧去重")
        pipeline.stage_extract(job, plan); self._say(job.log[-1])
        self._mark(55, "拼纯角色图集")
        pipeline.stage_build(job); self._say(job.log[-1])
        if job.paths["recipe"].exists():
            self._mark(90, "合成特效")
            pipeline.stage_paint(job); self._say(job.log[-1])
        self._mark(95, "验收")
        self._say(verify.format_report(pipeline.stage_verify(job)))
        self._mark(98, "出预览")
        pipeline.stage_preview(job); self._say(job.log[-1])
        self._mark(100, "完成")

    def apply_recipe(self, recipe: dict) -> dict:
        job = self.job
        if not job:
            return {"ok": False, "error": "还没有任务"}
        if self.busy:
            return {"ok": False, "error": "还在生成/合成，等完成再应用特效"}
        from .. import fx
        fx.save_recipe(recipe, job.paths["recipe"])
        self.stage = "running"
        threading.Thread(target=self._run, args=(self._repaint, job, recipe),
                         daemon=True).start()
        return {"ok": True}

    def _repaint(self, job, recipe: dict) -> None:
        self._mark(90, "合成特效")
        pipeline.stage_paint(job, recipe); self._say(job.log[-1])
        self._mark(95, "验收")
        self._say(verify.format_report(pipeline.stage_verify(job)))
        self._mark(98, "出预览")
        pipeline.stage_preview(job); self._say(job.log[-1])
        self._mark(100, "完成")

    # ------------------------------------------------------------ resource --
    def resource(self) -> dict:
        cur = config.resource_root()
        return {"path": str(cur) if cur else "", "found": bool(cur),
                "saved": bool(config.load_user_settings().get("resource")),
                "env": bool(os.environ.get("SEERPET_RESOURCE"))}

    def save_resource(self, path: str) -> dict:
        p = Path((path or "").strip().strip('"')) if (path or "").strip() else None
        if p is not None:
            if not p.exists():
                return {"ok": False, "error": f"目录不存在：{p}"}
            if not config.looks_like_resource(p):
                # 允许选到上层目录（serverFile/ 或 seer资源/）
                for sub in ("resource", "serverFile/resource", "serverFile"):
                    if config.looks_like_resource(p / sub):
                        p = p / sub
                        break
                else:
                    return {"ok": False, "error": "这个目录不像资源包（应包含 fightResource/ 或 pet/）"}
        try:
            config.save_user_setting("resource", str(p) if p else "")
        except OSError as exc:
            return {"ok": False, "error": f"写设置失败：{exc}"}
        cur = config.resource_root()
        return {"ok": True, "path": str(cur) if cur else ""}

    def ai_settings(self) -> dict:
        from .. import ai
        s = ai.load_settings()
        return {"base_url": s["base_url"], "model": s["model"], "has_key": bool(s.get("api_key"))}

    def save_ai_settings(self, base_url: str, model: str, api_key: str = "") -> dict:
        from .. import ai
        s = ai.save_settings(base_url, model, api_key)
        return {"ok": True, "base_url": s["base_url"], "model": s["model"],
                "has_key": bool(s.get("api_key"))}

    def ai_polish(self) -> dict:
        """Ask an LLM for a better VFX recipe, then repaint / verify / preview."""
        job = self.job
        if not job:
            return {"ok": False, "error": "还没有任务"}
        from .. import ai
        if not ai.load_settings().get("api_key"):
            return {"ok": False, "error": "先点「API 设置」填 API Key"}
        self.stage = "running"
        threading.Thread(target=self._run, args=(self._ai_polish, job), daemon=True).start()
        return {"ok": True}

    def _ai_polish(self, job) -> None:
        from .. import ai

        def prog(msg: str, frac: float) -> None:
            self._say(msg)
            self._mark(10 + 60 * frac, msg)

        out = ai.polish(job, progress=prog)
        self._say(f"AI 精修：{len(out['recipe'])} 行 recipe 已写入")
        for n in out.get("notes", []):
            self._say("  注意 " + n)
        self._mark(75, "合成特效")
        pipeline.stage_paint(job); self._say(job.log[-1])
        self._mark(88, "验收")
        self._say(verify.format_report(pipeline.stage_verify(job)))
        self._mark(96, "出预览")
        pipeline.stage_preview(job); self._say(job.log[-1])
        self._mark(100, "完成")

    def install_pet(self, select: bool = True) -> dict:
        job = self.job
        if not job:
            return {"ok": False, "error": "还没有任务"}
        if self.busy:
            # 合成还在写 build_fx/spritesheet.webp，这时拷过去可能拿到 0 字节
            return {"ok": False, "error": "还在生成/合成，等完成再安装"}
        try:
            out = pipeline.stage_install(job, select=select)
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, **out}

    def gallery(self) -> dict:
        return {"pets": install.gallery(), "active": _active_slug()}

    def select_pet(self, slug: str) -> dict:
        """Switch the desktop pet from a gallery card click."""
        out = install.select(slug)
        return {**out, "active": _active_slug()}

    def rotation(self) -> dict:
        return rotation.status()

    def delete_pet(self, slug: str) -> dict:
        """Remove an installed pet (moved to the trash, still recoverable)."""
        out = install.delete(slug)
        if out["ok"]:
            self._say(f"🗑 已删除 {slug} → {out['moved_to']}")
        return out

    def set_rotation(self, paused: bool) -> dict:
        # No _say() here: the page logs the result itself, and a buffered line
        # would surface later on the next poll.
        return rotation.set_paused(bool(paused))

    def env(self) -> dict:
        from .. import swf
        ok, msg = swf.available()
        return {"ffdec": ok, "ffdec_msg": msg,
                "resource": str(config.resource_root() or "未找到（走线上回退）"),
                "hermes": str(config.hermes_home()),
                "installed": install.installed()}


def _active_slug() -> str:
    return install.active_slug()


def main() -> int:
    import webview
    from .. import swf
    swf.kill_stale_children()      # 清掉上次强杀/崩溃留下的 java 孤儿
    api = Api()
    webview.create_window("Seer Pet Forge — 赛尔号精灵桌宠工坊",
                          str(_HTML), js_api=api, width=1180, height=860)
    webview.start()
    # closing the window while a build is running must not leave ffdec (java)
    # behind — on Windows the orphan keeps the install dir locked.
    swf.kill_children()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
