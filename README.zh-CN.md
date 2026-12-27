# Seer Pet Forge

[English](README.md) | **简体中文**

输入赛尔号精灵的名字或 id，端到端产出一只 **Hermes 桌宠**。

流程：拉取精灵 SWF → 用 [JPEXS FFDec](https://github.com/jindrapetrik/jpexs-decompiler) 导出全部动画组 →
给每个桌面状态挑动画 → 把技能特效垫在角色下层 → 量化验收 → 装成 Hermes 桌宠。
一条命令搞定，不用手动点 Flash 反编译器。

![九行图集预览](docs/preview-example.png)

## 产出是什么

一个 Hermes 桌宠格式的包：

| 文件 | 内容 |
|---|---|
| `spritesheet.webp` | 8 列 × 9 行、每格 192 × 208；每行前 6 格是循环动画 |
| `pet.json` | `{id, displayName, description, spritesheetPath}` |
| `preview.png` | 9 行全貌，深色底，肉眼检查用 |
| `report.json` | 验收数字（见「验收」） |

九行从上到下：`idle`、`running-right`、`running-left`、`waving`、`jumping`、`failed`、`waiting`、`running`、`review`。

尺寸统一：每只宠的**身体实心轮廓（alpha ≥ 128）高 180 px**（宽最多 180），按每行最收敛的那帧定尺。展开帧的光翼、光束、光环超出格子就裁掉——不然带大光效的精灵（如圣灵谱尼 1363×1213 的展开帧）会把身体压到 118 px。横扫体型（宽 > 高，如 klyk）受宽度约束夹住，不会裁到身体。

## 环境要求

- Windows 10/11（自动下载 JRE 那步只支持 Windows），Python 3.11+
- **不想装 Python？** 去 Releases 下 `SeerPetForge.exe`，自带 JRE 和 FFDec。
- 安装/激活桌宠走 [Hermes Agent](https://hermes-agent.nousresearch.com/docs)（`hermes pets …`）。
  没装 Hermes 一样能把图集、预览、验收报告做出来，只是 `make` 停在安装前那一步。

## 从源码安装

```bash
git clone https://github.com/jiapenger00-debug/seer-pet-forge.git
cd seer-pet-forge
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# 下载 FFDec + Temurin 21 JRE 到 tools/（约 70 MB，只需一次）
.venv\Scripts\python -m seerpet setup
.venv\Scripts\python -m seerpet doctor           # 环境自检
```

然后：

```bash
.venv\Scripts\python -m seerpet make 2000                       # 全流程，停在预览
.venv\Scripts\python -m seerpet make 索伦森 --install --select   # 制作、安装、激活
.venv\Scripts\python -m seerpet ui                              # 同样的流程，桌面窗口版
```

## 命令

| 命令 | 作用 |
|---|---|
| `make <query>` | 全流程（`--no-fx` 不加技能特效，`--install` 装进 Hermes，`--select` 激活） |
| `resolve <query>` | 名字 → id（BWIKI 重定向 API） |
| `skills <query>` | 列出这只精灵的技能表 |
| `analyze <query>` | 导出并画像所有动画组，同时出 `contact.png` |
| `plan <query>` | 打印自动方案，并解释每个状态为什么挑这个组 |
| `verify <workdir>` | 对一个已构建的工作目录重新验收 |
| `install <query>` | 安装一个已构建的工作目录 |
| `setup` | 把 FFDec + JRE 下载到 `tools/`（`--force` 强制重下） |
| `ai <query>` | **AI 精修**：让大模型重写 `recipe.json` 再重画+验收（`--base/--model/--key` 顺便存设置） |
| `doctor` | 检查 ffdec / 资源包 / Hermes |
| `ui` | pywebview 桌面界面 |

## 工作原理

```
resolve → 拉 SWF → ffdec 导出 → 分析动画组 → 出方案 → 构建角色图集
        → 叠加特效 → 验收 → 安装 / 激活
```

- **素材来源**：有本地资源包就用本地——`SEERPET_RESOURCE` → 界面里存的路径（左栏「资源包目录…」）
  → 自动检测（扫 C–H 盘的 `seer资源/serverFile/resource`）；都没有才走公开镜像
  `seer.61.com/resource` 下载（内容一致）。
- **选组是启发式的**：`analyze` 给每个动画组做画像（帧数、bbox 稳定性、姿态 IoU、
  像不像整只身体而不是零件或特写），`plan` 再按状态挑一个。它能保证「不是零件 / 不是特效层 /
  帧连续」，但判断不了这个组**语义上**是不是挥手——这就是 `contact.png` 的用处：
  所有能用的组都摊在一张图上，`plan.json` 可以直接手改。
- **特效**取这只精灵自己的技能 SWF，一个状态一个清晰图层，永远压在角色**下层**。
  只考虑技能表里**最后 10 个**技能（靠前的多半是小打击特效）。进化链上更高级形态的最后
  6 个技能也算候选（合计 ≤18）——烈火猴→烈焰猩猩、雷伊的 雷神天明闪/极光刃 在 雷神·雷伊。
  排序先看技能**威力**（取自 BWIKI），再看填充度 × 色相亲和度，所以大威力招式优先占背景层。
- **验收**是量化的，不是看着差不多——见下文。

### 代码里两条硬规则

1. **特效永远不碰角色**：先画特效、再贴角色格，验收用 alpha 掩码证明「不透明角色像素改动 = 0」。
2. **特效固定裁切框，绝不逐帧 bbox 适配**：逐帧适配会把生长动画压成等大，把小首帧吹成满格色块。

## 工作目录

`%LOCALAPPDATA%/seerpet/work/<slug>/`（可用 `SEERPET_WORK` 改）

| 文件 | 内容 |
|---|---|
| `exp/` | ffdec 导出的全部动画组 |
| `profiles.json` | 每组的帧数 / bbox / 姿态 IoU / 可用性判定 |
| `contact.png` | 全部组的联系表——**改方案就看这张** |
| `plan.json` | 每个状态用哪个组、哪段帧（可改） |
| `recipe.json` | 每行的特效图层（可改） |
| `build_base/` | 纯角色图集 |
| `build_fx/` | 叠完特效的最终图集 |
| `preview.png`、`true_scale.png` | 九行总览 / 真实 192 × 208 尺寸 |
| `report.json` | 验收报告 |

## AI 精修（调大模型改配方）

自动配方是启发式的（填充度 × 色相亲和度）。某行还是不好看时，「特效」页有一个 **✨ AI 精修** 按钮
（命令行：`seerpet ai <query>`）：它把这只精灵的技能特效表、当前 recipe、上一次验收报告发给
OpenAI 兼容的聊天模型，要一份更好的配方，再清洗、重画、验收。

工作流本身就是一份 **skill 文件** —— `seerpet/skills/fx_polish.md`，随软件打包，作为系统提示词发给模型：
行 ↔ 桌面状态的对应、优先用靠后/大威力技能、不是最终进化型时用最终进化型的技能、
尺寸/透明度/配色规则、recipe 格式都写在那。想改模型的思路，改这份 markdown 即可，不用动代码。

- 点一次「API 设置」填 base url / 模型 / Key 即可；DeepSeek、通义千问 compatible-mode、
  OpenAI、本地 llama.cpp 这类兼容接口都能用。
- Key 存在 `%LOCALAPPDATA%\seerpet\ai.json`，不进仓库；环境变量
  `SEERPET_AI_KEY` / `SEERPET_AI_BASE` / `SEERPET_AI_MODEL` 优先。
- 模型给什么都先夹紧再用：尺寸 ≤176px、不透明度 0.2–0.9、帧号必须真实存在、未知 group 直接丢，
  坏答案不会弄坏图集；画完照样跑 `verify`。

## 验收

`verify`（每次 `make` 结束也会跑）检查图集契约并写 `report.json`：

- 9 行 × 8 列，每格 192 × 208，没有空帧、没有空行
- 每行实际播放的 6 帧连续、不重复
- base 图集与最终图集之间，**不透明角色像素被改动 = 0**
- 角色在每个状态确实在动（idle 幅度最小，run/review 明显不同）
- 相邻帧重心位移不超阈值（不抖）

## 环境变量

| 变量 | 含义 |
|---|---|
| `SEERPET_RESOURCE` | 本地游戏资源包根目录（可选，不设则自动检测，最后才走线上镜像） |
| `SEERPET_WORK` | 工作目录根 |
| `SEERPET_JAVA` | 指定 java（默认：内嵌 `tools/jre` → `JAVA_HOME` → `PATH`） |
| `SEERPET_FFDEC` | ffdec 解压目录（或 jar 本身），默认 `tools/ffdec` |
| `HERMES_HOME` | Hermes 数据目录（默认 `%LOCALAPPDATA%/hermes`） |
| `SEERPET_AI_KEY` | AI 精修用的 API Key（也可以在界面里「API 设置」填一次） |
| `SEERPET_AI_BASE` | OpenAI 兼容 base url（默认 `https://api.deepseek.com`） |
| `SEERPET_AI_MODEL` | 模型名（默认 `deepseek-chat`） |

## 自己打包 exe

```bash
python tools/build_jre.py     # jlink 精简 JRE + ffdec → tools/（需要 JDK 21：--jdk / JDK_HOME / JAVA_HOME）
python tools/package.py       # GUI → dist/SeerPetForge/SeerPetForge.exe
python tools/package.py --cli # CLI → dist/seerpet/seerpet.exe
```

产物是**文件夹**（onedir），不是单文件：内嵌运行时约 77 MB，onefile 每次启动都要解压一遍。

打包踩过的三个坑，代码里都已处理：ffdec 不是单 jar（要带 `lib/` 和 `flashlib/`）；
PyInstaller 把入口当顶层脚本跑，相对导入会失效（所以有 `tools/entry_*.py`）；
冻结 exe 在中文 Windows 的 GBK 控制台打印 `✓` 会 `UnicodeEncodeError`（标准输出强制 UTF-8）。

## 已知限制

- 自动选组是启发式的，不是语义识别——某个状态看着不对，就看 `contact.png` 改 `plan.json`。
- 中文名转 slug 依赖 `pypinyin`；没装就退回 `seer<id>`。
- ffdec 只吃 ASCII 路径，工作目录必须不带中文。
- 自动下载 JRE 只支持 Windows；其他系统请自行安装 Java 21 并设置 `JAVA_HOME`。

## 致谢与许可

- 精灵和技能素材在运行期从游戏公开服务器拉取，版权归原主（淘米 / 赛尔号）。本仓库**不包含**任何游戏素材。
- 预编译的 release 里打包了两个第三方运行时：OpenJDK（Temurin，GPL-2.0 with Classpath Exception）
  和 [JPEXS FFDec](https://github.com/jindrapetrik/jpexs-decompiler)（LGPL-2.1）。
- 本项目自身代码采用 MIT 许可——见 [LICENSE](LICENSE)。
