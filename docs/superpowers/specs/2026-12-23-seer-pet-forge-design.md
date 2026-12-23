# Seer Pet Forge — 设计文档

日期：2026-12-23
目标目录：`D:\Coding\end2end_desk_pet`（git 管理）

## 1. 要解决什么

用户有一整套赛尔号精灵素材（本地资源包 `D:\seer资源\serverFile\resource\`），想要一个
**双击打开 → 输入精灵名字或 id → 端到端做出桌宠** 的软件。

现状是：这套流程散落在 `D:\video\seer_pets\work\` 下几十个一次性脚本里，每做一只都要
人工看图选动画组、人工挑技能特效、人工跑验收。本项目把这条流水线产品化。

## 2. 已验证的事实（全部实测，不是推断）

| 事实 | 证据 |
|---|---|
| 资源包里**只有 swf + mp3**，没有任何现成 PNG 图集 | 扩展名统计：43,243 swf / 1,496 mp3 |
| 宠物 SWF：`fightResource/pet/swf/` 1,883 个；低清 `pet/swf/` 508 个 | `ls \| wc -l` |
| 技能 SWF：`fightResource/skill/swf/` 19,698 个 | 同上 |
| 在线回退可用 | `http://seer.61.com/resource/...` 301→https；下的 2000.swf md5 `acf1fe01a601eea2a25a3a91fa651432` 与本地**完全一致** |
| 资源包里**没有**名字→id 索引 | 6 层深度内找不到任何 xml/json/csv/txt |
| 名字→id 靠 BWIKI | `api.php?action=query&titles=<名>&redirects=1` 返回重定向目标 `精灵:<id>` |
| 技能表能从 BWIKI 扒 | `精灵:2000` 页含 15 个 `技能:<sid>` 链接 |
| 主角组有命名规律 | 导出目录名带 `_pet` 后缀 = 主角组（164→`DefineSprite_80_pet` 30 帧） |
| ffdec 导出很快 | 164（13 组）完整 JDK 7–8 秒 |
| **最小 JRE 必须含 `java.compiler`** | 只给 java.base/desktop 会 `NoClassDefFoundError: javax/tools/JavaFileManager`；补上后 50 MB 可正常导出 13 组 |

## 3. 用户已拍板的三个决策

1. **形态**：pywebview 图形界面（输入框 + 进度 + 预览），另留命令行入口
2. **自动化程度**：自动出方案 + 预览 + 界面里可改（选组 / 选特效），确认后再安装
3. **Java 依赖**：jlink 压最小 JRE 随包内嵌（实测 50 MB，双击即用）

## 4. 架构

```
seerpet/
  config.py      路径与常量（资源包、tools、Hermes home、workspace）
  resolve.py     名字 → id（BWIKI 重定向 API + 本地缓存）
  sources.py     素材定位：本地资源包 → 在线回退（带 md5 记录）
  swf.py         JPEXS 导出 sprite（内嵌 JRE + ffdec.jar）
  analyze.py     分组画像：帧数 / bbox / 画布 / alpha 统计 / 联系表
  plan.py        自动选组 → plan.json（可在界面改）
  extract.py     按 plan 抽帧 + 去重
  build.py       逐行归一化构图 + 合成跳跃 + 朝向规则
  fx.py          技能特效：扒技能表 → 导出 → alpha 筛查 → 背景合成（recipe.json 可改）
  verify.py      量化验收：bbox / 朝向 / 角色像素零改动 / 特效可见度 / 单元格质量 / md5
  install.py     写 pets/<slug>/ + hermes pets select
  pipeline.py    阶段编排（每阶段可单独重跑，进度事件）
  cli.py         命令行入口
  ui/            pywebview 前端
```

### 阶段流水线

```
resolve → fetch → export → analyze → plan ──(人工可改)──► extract → build
                                                    │
                                                    ▼
                        fx ──(recipe 可改)──► verify ──(人工确认)──► install
```

每个阶段把产物落在 workspace（`%LOCALAPPDATA%/seerpet/work/<slug>/`），
中间产物（`plan.json` / `recipe.json`）是**可编辑的数据文件**，界面和命令行都能改。

### 关键技术点

**逐行归一化构图**（不是全局统一 scale）
每行按「该行最高帧」归一化到同一角色高度，x 逐帧居中、y 用行并集。
原因：部分精灵的动作组放大倍率与待机组不一致，全局 scale 会溢出或缩成一个小点。

**朝向规则**
row1 = row0 的**逐格镜像**，row2 = row0。在最终 cell 上重套一遍，
避免缩放逻辑重复处理导致朝向错误。

**合成跳跃行**
多数精灵 SWF 没有跳跃循环，row4 由 idle 行按曲线合成（整体缩 0.85–0.9 腾出头顶空间）。

**特效在角色下层**
背景特效先画、角色 cell 后贴，物理上不可能盖住角色。
验收用 alpha 掩码 diff 证明「角色像素改动 = 0」。

**ffdec 只能用英文路径**
输入输出都走 ASCII 路径，中文目录会失败。

## 5. 界面

pywebview 单窗口，五个区块：

1. **输入**：名字或 id + 「开始」
2. **进度**：当前阶段 + 日志流
3. **预览**：九行带标签预览图 + 真实尺寸逐行 GIF
4. **方案编辑**：每个状态下拉框（选哪个动画组、帧窗口）、每个特效下拉框
5. **安装**：「安装并激活」按钮 + 回档说明

命令行：`seerpet make 2000`、`seerpet make 索伦森`、`seerpet verify <slug>`。

## 6. 打包

- jlink 生成最小 JRE（含 `java.compiler` 等 16 个模块，约 50 MB）→ `tools/jre/`
- ffdec.jar → `tools/ffdec.jar`
- PyInstaller 打成 onedir（不是 onefile：JRE 太大，onefile 每次解压 50 MB 太慢）

## 7. 不做的事

- 不做多用户 / 不联网账号
- 不改用户已有的桌宠（只新增 slug，或覆盖同名 slug 前先备份）
- 不把程序合成的特效冒充游戏原素材（recipe 里 `halo` 是程序光晕，界面上明确标注）
