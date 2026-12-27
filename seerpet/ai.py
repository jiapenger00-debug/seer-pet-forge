"""LLM-assisted VFX polish ("AI 精修").

The automatic recipe is a heuristic (fill × hue affinity). When it guesses
badly, the old next step was hand-editing recipe.json. This asks an
OpenAI-compatible chat model for a better recipe instead, validates the answer
and repaints — no human picking frames.

Works with any OpenAI-compatible endpoint (DeepSeek, Qwen/DashScope compatible
mode, OpenAI, a local llama.cpp server …). The API key is stored OUTSIDE the
repo in ``<workspace root>/ai.json`` (or passed through env vars), so it can
never end up in a commit.

    SEERPET_AI_BASE   e.g. https://api.deepseek.com
    SEERPET_AI_MODEL  e.g. deepseek-chat
    SEERPET_AI_KEY    the key
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

from . import config

DEFAULT_BASE = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
MAX_W = 176          # verify fails above this (bbox must stay 8px off the cell edge)
MAX_OPACITY = 0.9
MIN_OPACITY = 0.2

ROW_LABEL = {0: "idle 待机", 3: "waving 完成", 4: "jumping", 5: "failed 失败",
             6: "waiting 等输入", 7: "running 回复中", 8: "review 思考"}
ALLOWED_ROWS = (0, 3, 4, 5, 6, 7, 8)


# ----------------------------------------------------------------- settings --
def settings_path() -> Path:
    return config.workspace().parent / "ai.json"


def load_settings() -> dict:
    out = {"base_url": DEFAULT_BASE, "model": DEFAULT_MODEL, "api_key": ""}
    p = settings_path()
    if p.exists():
        try:
            out.update({k: v for k, v in json.loads(p.read_text(encoding="utf-8")).items()
                        if k in out and v})
        except (OSError, ValueError):
            pass
    for env, key in (("SEERPET_AI_BASE", "base_url"), ("SEERPET_AI_MODEL", "model"),
                     ("SEERPET_AI_KEY", "api_key")):
        v = os.environ.get(env)
        if v:
            out[key] = v
    return out


def save_settings(base_url: str, model: str, api_key: str) -> dict:
    cur = load_settings()
    out = {"base_url": (base_url or cur["base_url"]).strip() or DEFAULT_BASE,
           "model": (model or cur["model"]).strip() or DEFAULT_MODEL,
           "api_key": (api_key or "").strip() or cur.get("api_key", "")}
    p = settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


# ------------------------------------------------------------------- client --
def _endpoint(base_url: str) -> str:
    b = base_url.strip().rstrip("/")
    if b.endswith("/v1") or b.endswith("/compatible-mode/v1"):
        return b + "/chat/completions"
    return b + "/v1/chat/completions"


def chat(messages: list[dict], settings: dict | None = None, timeout: int = 180,
         temperature: float = 0.2) -> str:
    """One non-streaming chat completion; returns the message content."""
    s = settings or load_settings()
    if not s.get("api_key"):
        raise RuntimeError("还没填 API Key（点「API 设置」填一次即可）")
    body = json.dumps({"model": s["model"], "messages": messages,
                       "temperature": temperature, "stream": False}).encode("utf-8")
    req = urllib.request.Request(
        _endpoint(s["base_url"]), data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {s['api_key']}",
                 "User-Agent": config.UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"模型接口报错 HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise RuntimeError(f"连不上模型接口（{type(exc).__name__}: {exc}）") from exc
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError) as exc:
        raise RuntimeError(f"接口返回看不懂：{str(data)[:300]}") from exc


# ------------------------------------------------------------------- prompt --
SKILL_FILE = Path(__file__).with_name("skills") / "fx_polish.md"


def skill_text() -> str:
    """The bundled workflow prompt (`seerpet/skills/fx_polish.md`).

    Kept as a markdown file, not inline code: it is a skill the user can read,
    edit and version, and it is shipped inside the frozen exe as package data.
    """
    try:
        return SKILL_FILE.read_text(encoding="utf-8")
    except OSError:
        return ""


def _effects_brief(effects: list[dict]) -> str:
    lines = []
    for e in effects:
        hue = e.get("hue")
        origin = e.get("origin", "")
        lines.append(
            f"- sid={e['sid']} 名字={e.get('name', '')} group={e['group']} "
            f"power={e.get('power')} fill={e.get('fill', e.get('score'))} "
            f"hue={'-' if hue is None else round(hue)}° origin={origin} 帧={e.get('frames')}")
    return "\n".join(lines)


def build_messages(job, effects: list[dict], recipe: dict, report: dict | None = None) -> list[dict]:
    sys = skill_text() or (
        "你是游戏美术总监，负责给一张桌宠精灵图集挑选技能特效背景层。只输出 JSON。")
    rows = "\n".join(f"  行{r}: {v}" for r, v in ROW_LABEL.items())
    report_txt = ""
    if report and report.get("fx", {}).get("rows"):
        report_txt = "上次验收的特效可见度（effect_px 越大越明显）：\n" + "\n".join(
            f"  行{r['row']} {r['name']}: effect_px={r.get('effect_px')} mean_alpha={r.get('mean_alpha')}"
            for r in report["fx"]["rows"])
    pet_hue = ""
    try:
        from . import fx as _fx
        sheet = job.paths["base"] / "spritesheet.webp"
        tint = _fx._char_tint(sheet) if sheet.exists() else None
        if tint:
            pet_hue = f"角色主色约 {round(_fx.hue_of(tint))}°（RGB {tint}）"
    except Exception:
        pet_hue = ""
    user = f"""宠物：{job.name}（赛尔号 id {job.pid}）。{pet_hue}
图集：8 列 × 9 行，每格 192×208，每行前 6 帧循环。行 1/2 由行 0 自动派生，不要写。
可写行：
{rows}

可选特效（只能从这里挑，group 原样照抄；origin 表明它来自哪只精灵）：
{_effects_brief(effects)}

当前 recipe（自动生成的，可以改）：
{json.dumps(recipe, ensure_ascii=False)}

{report_txt}

按上面的工作流给出改进后的 recipe：只输出 JSON 对象 {{"0": [...], "3": [...], ...}}。"""
    return [{"role": "system", "content": sys}, {"role": "user", "content": user}]


# ------------------------------------------------------------------ parsing --
def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (fences tolerated)."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except ValueError:
        pass
    start = text.find("{")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("模型回复里找不到 JSON 对象")


def _clamp(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def sanitize_recipe(raw: dict, effects: list[dict], fx_root: Path) -> tuple[dict, list[str]]:
    """Validate what the model proposed; anything unusable is dropped, not trusted."""
    notes: list[str] = []
    by_group = {e["group"]: e for e in effects}
    out: dict[str, list] = {}
    for row_s, layers in (raw or {}).items():
        try:
            row = int(row_s)
        except (TypeError, ValueError):
            continue
        if row not in ALLOWED_ROWS or not isinstance(layers, list):
            notes.append(f"跳过非法的行 {row_s}")
            continue
        clean: list = []
        for layer in layers:
            if not isinstance(layer, list) or not layer:
                continue
            if layer[0] == "halo" and len(layer) >= 7:
                color = [int(_clamp(c, 0, 255, 150)) for c in (list(layer[1]) + [150] * 3)[:3]]
                clean.append(["halo", color,
                              int(_clamp(layer[2], 60, 240, 180)),
                              int(_clamp(layer[3], 60, MAX_W, 170)),
                              int(_clamp(layer[4], 60, MAX_W, 170)),
                              int(_clamp(layer[5], -40, 40, 0)),
                              int(_clamp(layer[6], -40, 40, 0))])
                continue
            if len(layer) < 8:
                continue
            e = by_group.get(layer[0])
            if not e:
                notes.append(f"行{row}: 未知 group {layer[0]}")
                continue
            d = fx_root / e["group"]
            have = {int(p.stem) for p in d.glob("*.png") if p.stem.isdigit()}
            frames = [int(f) for f in layer[1] if str(f).lstrip("-").isdigit()
                      and int(f) in have][:6]
            if len(frames) < 6:
                frames = e["frames"]
            clean.append([e["group"], frames,
                          _clamp(layer[2], MIN_OPACITY, MAX_OPACITY, 0.55), 0,
                          int(_clamp(layer[4], 40, MAX_W, 176)),
                          int(_clamp(layer[5], 40, MAX_W, 176)),
                          int(_clamp(layer[6], -40, 40, 0)),
                          int(_clamp(layer[7], -40, 40, 0)),
                          1.0, 1.0, e.get("rect")])
        if clean:
            out[str(row)] = clean
    return out, notes


# -------------------------------------------------------------------- polish --
def polish(job, settings: dict | None = None, progress=None) -> dict:
    """Ask the model for a better recipe and save it to the job's recipe.json."""
    from . import fx

    p = job.paths
    effects = json.loads(p["effects"].read_text(encoding="utf-8"))
    recipe = json.loads(p["recipe"].read_text(encoding="utf-8")) if p["recipe"].exists() else {}
    report = None
    if p["report"].exists():
        try:
            report = json.loads(p["report"].read_text(encoding="utf-8"))
        except ValueError:
            report = None
    if progress:
        progress("AI 精修：请求模型 …", 0.2)
    reply = chat(build_messages(job, effects, recipe, report), settings)
    raw = extract_json(reply)
    clean, notes = sanitize_recipe(raw, effects, p["fx_root"])
    if not clean:
        raise ValueError("模型没给出可用的 recipe：" + (reply[:300] or "空回复"))
    fx.save_recipe(clean, p["recipe"])
    if progress:
        progress("AI 精修：配方已写入 recipe.json", 0.6)
    return {"recipe": clean, "notes": notes, "reply": reply}
