# Seer Pet Forge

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
| `doctor` | check ffdec / resource pack / Hermes |
| `ui` | pywebview desktop UI |

## How it works

```
resolve → fetch SWF → ffdec export → analyze groups → plan → build base sheet
        → compose VFX → verify → install / activate
```

- **Sources.** Pet and skill SWFs are downloaded from the public mirror
  (`seer.61.com/resource`) on demand. If you keep a local unpack of the game resource pack,
  point `SEERPET_RESOURCE` at it and it is preferred over the network.
- **Planning is heuristic.** `analyze` profiles every animation group (frame count, bbox
  stability, pose IoU, whether it looks like a full body rather than a part or a close-up) and
  `plan` picks one per state. It guarantees "not a part / not an effect layer / contiguous
  frames" — it cannot tell whether a group is *semantically* a wave. That is what `contact.png`
  is for: everything usable is laid out there, and `plan.json` is hand-editable.
- **VFX** come from the pet's own skill SWFs, one clear layer per state, always composited
  *under* the character. Only the last 10 skills in the skill table are considered (the earlier
  ones are mostly small hits).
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
| `SEERPET_RESOURCE` | local game resource pack root (optional; unset = download from the online mirror) |
| `SEERPET_WORK` | work directory root |
| `SEERPET_JAVA` | java executable to use (default: bundled `tools/jre`, then `JAVA_HOME`, then `PATH`) |
| `SEERPET_FFDEC` | ffdec unpack dir (or the jar) — default `tools/ffdec` |
| `HERMES_HOME` | Hermes data dir (default `%LOCALAPPDATA%/hermes`) |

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

## 中文速览

输入赛尔号精灵的名字或 id，端到端产出一只 **Hermes 桌宠**（8×9 格 192×208 图集 + 预览 + 验收报告），
并可一键安装激活。

```bash
python -m seerpet setup        # 首次：下载 FFDec + JRE 到 tools/
python -m seerpet make 2000    # 全流程，停在预览
python -m seerpet make 索伦森 --install --select
python -m seerpet ui           # 图形界面
```

- 精灵/技能 SWF 默认从官网镜像现拉；有本地资源包就设 `SEERPET_RESOURCE` 指向它。
- 没装 Hermes 也能用，只是 `--install` 那步会跳过（图集、预览、报告照出）。
- 自动选组是启发式的：看 `contact.png`，不满意就改 `plan.json`。
- 两条硬规则：特效永远在角色下层（验收里角色像素改动必须为 0）；特效用固定裁切框，不逐帧适配。
- 打包好的 Windows exe 在 Releases，不用装 Python。
