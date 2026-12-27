# Seer Pet Forge

**English** | [简体中文](README.zh-CN.md)

Turn a Seer (赛尔号) sprite into a **Hermes desktop pet**.

Give it a pet name or id — it fetches the pet's SWF, exports every animation group with
[JPEXS FFDec](https://github.com/jindrapetrik/jpexs-decompiler), picks the animation for each
desktop state, composes skill VFX underneath, verifies the result, and installs it as a
Hermes pet. One command, no clicking through a Flash decompiler.

![Nine-row atlas preview](docs/preview-example.png)

## What you get

A pet package in the Hermes pet format:

| File | What it is |
|---|---|
| `spritesheet.webp` | 8 columns × 9 rows of 192 × 208 cells; the first 6 cells of a row are the animation |
| `pet.json` | `{id, displayName, description, spritesheetPath}` |
| `preview.png` | all 9 rows on a dark background, for eyeballing the result |
| `report.json` | the verification numbers (see *Verification*) |

Rows, top to bottom: `idle`, `running-right`, `running-left`, `waving`, `jumping`, `failed`,
`waiting`, `running`, `review`.

Uniform size: every pet's **opaque body silhouette (alpha ≥ 128) is 180 px tall** (at most
180 wide), sized from each row's most compact frame. Spread-frame wings, beams and halos that
run past the cell are cropped — otherwise a pet with big fx (圣灵谱尼's 1363×1213 spread frame)
shrinks its own body to 118 px. Wide-bodied pets (wider than tall, e.g. klyk) are clamped by the
width constraint so their body is never cut.

## Requirements

- Windows 10/11 (the automatic JRE download is Windows-only), Python 3.11+
- **No Python?** Grab the prebuilt `SeerPetForge.exe` from Releases — it bundles its own JRE
  and FFDec.
- Installing/activating the pet uses [Hermes Agent](https://hermes-agent.nousresearch.com/docs)
  (`hermes pets …`). Without Hermes you can still build and inspect atlases — `make` just stops
  before the install step.

## Install (from source)

```bash
git clone https://github.com/jiapenger00-debug/seer-pet-forge.git
cd seer-pet-forge
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# downloads FFDec + a Temurin 21 JRE into tools/  (~70 MB, needed once)
.venv\Scripts\python -m seerpet setup
.venv\Scripts\python -m seerpet doctor           # environment self-check
```

Then:

```bash
.venv\Scripts\python -m seerpet make 2000                       # end-to-end, stops at the preview
.venv\Scripts\python -m seerpet make 索伦森 --install --select   # build, install, activate
.venv\Scripts\python -m seerpet ui                              # same thing in a desktop window
```

## Commands

| Command | What it does |
|---|---|
| `make <query>` | full pipeline (`--no-fx` skip skill VFX, `--install` install into Hermes, `--select` activate) |
| `resolve <query>` | name → id (BWIKI redirect API) |
| `skills <query>` | list that pet's skill table |
| `analyze <query>` | export every animation group and profile it; writes `contact.png` |
| `plan <query>` | print the automatic plan and why it chose each group |
| `verify <workdir>` | re-run the acceptance checks on a finished workdir |
| `install <query>` | install an already-built workdir |
| `setup` | download FFDec + JRE into `tools/` (`--force` to re-fetch) |
| `ai <query>` | **AI 精修**: ask an OpenAI-compatible model to rewrite `recipe.json`, then repaint + verify (`--base/--model/--key` save the settings) |
| `doctor` | check ffdec / resource pack / Hermes |
| `ui` | pywebview desktop UI |

## How it works

```
resolve → fetch SWF → ffdec export → analyze groups → plan → build base sheet
        → compose VFX → verify → install / activate
```

- **Sources.** A local unpack of the game resource pack is used when found: `$SEERPET_RESOURCE`,
  else the path saved in the UI (left panel → *资源包目录…*), else auto-detection scans fixed
  drives for `seer资源/serverFile/resource`. With none of them it downloads from the public
  mirror (`seer.61.com/resource`) — same bytes.
- **Planning is heuristic.** `analyze` profiles every animation group (frame count, bbox
  stability, pose IoU, whether it looks like a full body rather than a part or a close-up) and
  `plan` picks one per state. It guarantees "not a part / not an effect layer / contiguous
  frames" — it cannot tell whether a group is *semantically* a wave. That is what `contact.png`
  is for: everything usable is laid out there, and `plan.json` is hand-editable.
- **VFX** come from the pet's own skill SWFs, one clear layer per state, always composited
  *under* the character. Only the last 10 skills in the skill table are considered (the earlier
  ones are mostly small hits). Later forms of the same evolution chain also contribute their
  last 6 skills (max 18) — 烈火猴's own moves are tiny, 烈焰猩猩 has the big ones; 雷伊's
  雷神天明闪 / 极光刃 live on 雷神·雷伊. Rows are ranked by base **power** (威力, read from the
  wiki) first, then fill × hue affinity — so the biggest moves carry the backdrop.
- **Verification** is quantitative, not a vibe check — see below.

### Two rules the code enforces

1. **Effects never touch the character.** VFX are drawn first, the character cell is pasted on
   top, and the report proves it with an alpha mask: changed opaque character pixels = 0.
2. **Effects are cropped with a fixed rect, never per-frame bboxes.** Per-frame fitting squashes
   a growing animation to a constant size and blows a tiny first frame up into a full-cell blob.

## Work directory

`%LOCALAPPDATA%/seerpet/work/<slug>/` (override with `SEERPET_WORK`)

| File | What it is |
|---|---|
| `exp/` | every animation group ffdec exported |
| `profiles.json` | per-group frames / bbox / pose IoU / usability verdict |
| `contact.png` | all groups in one contact sheet — **this is what you edit the plan against** |
| `plan.json` | which group + which frames feed each state (editable) |
| `recipe.json` | the VFX layers per row (editable) |
| `build_base/` | character-only atlas |
| `build_fx/` | final atlas with VFX |
| `preview.png`, `true_scale.png` | 9-row overview / real 192 × 208 size |
| `report.json` | verification report |

## AI polish (LLM-assisted recipe)

The automatic recipe is a heuristic (fill × hue affinity). When a row still looks wrong,
the **特效** tab has a **✨ AI 精修** button (CLI: `seerpet ai <query>`): it hands the pet's
effect table, the current recipe and the last verify report to an OpenAI-compatible chat
model and asks for a better one, then sanitises and repaints it.

The workflow is itself a **skill file** — `seerpet/skills/fx_polish.md` — shipped with the app
and sent as the system prompt: row ↔ desktop-state meanings, “prefer the late / high-power
skills”, “if the pet is not its final evolution, use the final evolution's skills too”,
size / opacity / hue rules, and the recipe format. Edit that markdown to change how the model
thinks; no code change needed.

- Fill *API 设置* once (base url / model / key) — any OpenAI-compatible endpoint works
  (DeepSeek, Qwen compatible-mode, OpenAI, a local server).
- The key is stored in `%LOCALAPPDATA%/seerpet/ai.json`, never in the repo. Env vars
  `SEERPET_AI_KEY` / `SEERPET_AI_BASE` / `SEERPET_AI_MODEL` override it.
- Whatever the model answers is clamped before use: sizes ≤ 176 px, opacity 0.2–0.9,
  frames must exist in that group, unknown groups are dropped — a bad answer cannot break
  the atlas, and `verify` still runs afterwards.

## Verification

`verify` (also run at the end of every `make`) checks the atlas contract and writes
`report.json`:

- 9 rows × 8 columns, every cell 192 × 208, no empty frame or empty row
- the 6 played frames of a row are contiguous and non-duplicated
- zero **changed** fully-opaque character pixels between the base sheet and the final sheet
- the character actually *moves* per state (idle minimal, run/review clearly different)
- frame-to-frame centroid shift stays inside a bound (no jitter)

## Environment variables

| Variable | Meaning |
|---|---|
| `SEERPET_RESOURCE` | local game resource pack root (optional; auto-detected when unset, online mirror as last resort) |
| `SEERPET_WORK` | work directory root |
| `SEERPET_JAVA` | java executable to use (default: bundled `tools/jre`, then `JAVA_HOME`, then `PATH`) |
| `SEERPET_FFDEC` | ffdec unpack dir (or the jar) — default `tools/ffdec` |
| `HERMES_HOME` | Hermes data dir (default `%LOCALAPPDATA%/hermes`) |
| `SEERPET_AI_KEY` | API key for AI 精修 (or fill it once in the UI's *API 设置*) |
| `SEERPET_AI_BASE` | OpenAI-compatible base url (default `https://api.deepseek.com`) |
| `SEERPET_AI_MODEL` | model name (default `deepseek-chat`) |

## Build the exe yourself

```bash
python tools/build_jre.py     # jlink-minimal JRE + ffdec → tools/  (needs a JDK 21: --jdk / JDK_HOME / JAVA_HOME)
python tools/package.py       # GUI  → dist/SeerPetForge/SeerPetForge.exe
python tools/package.py --cli # CLI  → dist/seerpet/seerpet.exe
```

The output is a **folder** (onedir), not a single file: the bundled runtime is ~77 MB and
onefile would re-extract it on every launch.

Three packaging traps, all handled in the code: ffdec is not a single jar (it needs its `lib/`
and `flashlib/`); PyInstaller runs the entry as a top-level script, so relative imports break
(hence `tools/entry_*.py`); and a frozen exe on a zh-CN console is GBK, where printing `✓`
raises `UnicodeEncodeError` (stdout is forced to UTF-8).

## Known limitations

- Automatic group selection is heuristic, not semantic — check `contact.png` and edit
  `plan.json` when a state looks wrong.
- Chinese names are transliterated with `pypinyin`; without it the slug falls back to `seer<id>`.
- ffdec only accepts ASCII paths, so the work directory must stay ASCII.
- The automatic JRE download only runs on Windows. Elsewhere install Java 21 yourself and set
  `JAVA_HOME`.

## Credits and licensing

- Pet and skill assets are fetched at runtime from the game's public servers and remain the
  property of their owner (Taomee / 赛尔号). This repository ships **no** game assets.
- The prebuilt release bundles two third-party runtimes: OpenJDK (Temurin, GPL-2.0 with
  Classpath Exception) and [JPEXS FFDec](https://github.com/jindrapetrik/jpexs-decompiler)
  (LGPL-2.1).
- This project's own code is MIT — see [LICENSE](LICENSE).

---

简体中文完整说明：[README.zh-CN.md](README.zh-CN.md)
