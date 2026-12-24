# Seer Pet Forge

赛尔号精灵 → Hermes 桌宠，**端到端**：输入名字或 id，产出九行图集 + 预览 + 验收报告，可一键安装激活。

## 现状

| 部分 | 状态 |
|---|---|
| 核心流水线（resolve → export → analyze → plan → build → fx → verify → install） | ✅ 实测跑通（164 全流程，验收 ✓ 通过） |
| 命令行 `python -m seerpet make <名字或id>` | ✅ 实测 |
| pywebview 界面 | ✅ 进程能起来；**窗口渲染未做目视确认**（当时机器锁屏） |
| 内嵌 JRE + ffdec | ✅ 实测（jlink 52 MB + ffdec 27 MB，冻结 exe 内跑通导出） |
| 打包 exe | ✅ `dist/SeerPetForge/SeerPetForge.exe`（GUI，159 MB 文件夹）、`dist/seerpet/seerpet.exe`（命令行） |

## 打包

```bash
.venv/Scripts/python.exe -m pip install pyinstaller
.venv/Scripts/python.exe tools/build_jre.py     # 内嵌 JRE + ffdec → tools/
.venv/Scripts/python.exe tools/package.py       # GUI 版 → dist/SeerPetForge/
.venv/Scripts/python.exe tools/package.py --cli # 命令行版 → dist/seerpet/
```

产物是**文件夹**（onedir），不是单文件：内嵌运行时 77 MB，onefile 每次启动都要解压一遍。

打包时踩过的三个坑，都已修在代码里：

1. ffdec **不是单 jar**，必须连 `lib/`（20 MB 依赖）和 `flashlib/` 一起带，否则 `NoClassDefFoundError: Timelined`。
2. PyInstaller 把入口当顶层脚本跑，**相对导入失效** → 用 `tools/entry_*.py` 绝对导入入口。
3. 冻结 exe 在中文 Windows 的 **GBK 控制台**打印 `✓`/中文会 `UnicodeEncodeError` → 强制 UTF-8。


## 快速开始

```bash
cd D:\Coding\end2end_desk_pet
uv venv .venv && uv pip install --python .venv/Scripts/python.exe -r requirements.txt

.venv/Scripts/python.exe -m seerpet doctor          # 环境自检
.venv/Scripts/python.exe -m seerpet make 2000       # 全流程，停在预览
.venv/Scripts/python.exe -m seerpet make 索伦森 --install --select
.venv/Scripts/python.exe -m seerpet ui              # 图形界面
```

## 命令

| 命令 | 作用 |
|---|---|
| `make <query>` | 全流程（`--no-fx` 不加特效，`--install` 安装，`--select` 激活） |
| `resolve <query>` | 名字 → id（BWIKI 重定向 API） |
| `skills <query>` | 列出这只精灵的技能表 |
| `analyze <query>` | 导出并画像所有动画组 + 出联系表 |
| `plan <query>` | 只生成自动方案并解释 |
| `verify <workdir>` | 重新验收 |
| `install <query>` | 安装已构建的工作目录 |
| `doctor` | ffdec / 资源包 / Hermes 自检 |
| `ui` | 图形界面 |

## 工作目录产物

`%LOCALAPPDATA%/seerpet/work/<slug>/`

| 文件 | 说明 |
|---|---|
| `exp/` | ffdec 导出的全部动画组 |
| `profiles.json` | 每组的帧数 / bbox / 姿态 IoU / 可用性判定 |
| `contact.png` | 全部组联系表（绿✓可用）——**人工改方案时看这张** |
| `plan.json` | 每个状态用哪个组、哪段帧（可改） |
| `recipe.json` | 每行的特效图层（可改） |
| `build_base/` | 纯角色图集 |
| `build_fx/` | 加特效后的最终图集 |
| `preview.png` / `true_scale.png` | 九行总览 / 真实 192×208 |
| `report.json` | 量化验收报告 |

## 两条硬规则

1. **特效永远在角色下层**——先画特效再贴角色 cell，物理上盖不住；验收用 alpha 掩码证明「角色像素改动 = 0」。
2. **特效用固定裁切 rect，不用逐帧 bbox 适配**——逐帧适配会把生长动画压成等大、把小的首帧吹成满格色块（索伦森那个"巨环套小人"就是这么来的）。

## 已知限制

- **自动选组是启发式，不是语义识别**。它保证不选到零件/特写/特效层、行内连贯，但「wave 是不是挥手」「fail 是不是垂耳」它判断不了——需要看 `contact.png` 在界面里改 `plan.json`。
- 中文名 slug 依赖 `pypinyin`；没装就退回 `seer<id>`。
- ffdec 只吃 ASCII 路径，工作目录必须是无中文的。

## 环境变量

| 变量 | 作用 |
|---|---|
| `SEERPET_RESOURCE` | 本地资源包根目录（默认 `D:/seer资源/serverFile/resource`） |
| `SEERPET_WORK` | 工作目录根 |
| `SEERPET_JAVA` | 指定 java.exe（默认找内嵌 JRE，再找旧 JDK） |
