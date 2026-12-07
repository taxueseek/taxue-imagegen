---
name: taxue-imagegen
version: 1.24.1
updated: 2026-12-04
agent_created: true
description: >-
  WorkBuddy 专属生图 Skill(仅在 WorkBuddy 内运行：出图走 WorkBuddy ImageGen，填槽与验收由 Agent 调用 scripts/*.py 完成；同系列另三个技能为通用技能，不绑平台/模型/Agent)。 基准模型 hunyuan-image——全部硬底线与验收阈值在它上面实测；其它模型原则上可用，换模型须重校阈值。 积分：单张约 5-10，每轮改进=一次全新出图=再扣一次，多轮打磨须先告知。
  元提示词库 + 出图工作流，五种类型——类型 A 竖版概念海报(管图文关系与尺度反差)、
  类型 B 手绘群像插画(管多角色差异化)、类型 C 写实包装 Mockup(棚拍实物做底 + 编辑风单色专色版面)、
  类型 D 叙事分镜(漫剧切片，双 LOCK 一致性锚跨帧复现)、
  类型 E 多格排版(精灵图/系列海报/邮票组/设定表，每格独立成品靠统一规格串组)。
  触发：生图、出图、生成图片、画一张、海报、概念海报、封面、KV、专辑封面、插画、群像、图鉴、角色设定、
  中文海报、汉字标题、汉字巨字、繁体、旧宋体、民国铅印、木刻宣传画、--cn、
  元提示词、ImageGen、画幅比例怎么选、去水印、水印、rmwm、fill_meta、postcheck、
  产品包装、包装图、mockup、包装样机、分镜、漫剧、绘本、连环画、storyboard、
  多格、九宫格、精灵图、sprite sheet、图集、系列海报、邮票组、表情包、角色设定表、
  云端修复、后处理、验收、检查这张图、能不能交付、复检、量测、泛黄、留白不够、
  平台署名水印、右下角署名、换文案、探索模式、多风格扫描、在豆包或即梦里跑。
  注意：只处理本技能自己出的图；与生图链路无关的独立修图任务(外部照片美颜/老照片修复、
  外来图的去水印)不接，路由到官方 buddy-image-processing(外来图去水印走 #6 的云端 erase)。
---

# WorkBuddy 生图元提示词库

> **定位**：WorkBuddy 专属生图工作流，基准模型 `hunyuan-image`（换模型先跑 `calibrate_thresholds.py` 重校阈值）。五种类型先选再填，不混用。

## 0. 出图前三件事（不可跳）

1. **先报积分**：单张约 5–10 积分，每轮改进 = 全新出图再扣一次；批量（≥5 张）或多轮打磨先说明累计消耗并确认。
2. **先定画幅**：按 §1 尺寸表一次定死，避免重出翻倍扣费。
3. **先走编译**：A/B/C/E 默认走 `fill_meta.py`（已内嵌 `preflight.py`，禁止再重复单跑 `preflight`）；仅手写提示词或类型 D 时单跑 `preflight.py`。

## 1. 类型路由与画幅速查

| 类型 | 适用场景 | 默认入口 | 指定/默认尺寸 |
|---|---|---|---|
| **A · 概念海报** | 海报 / 展览 KV / 专辑封面 / 书封；含 `--cn` 中文巨字轨与 `--variant interleave\|wide\|rules` | `fill_meta.py A` | 2:3 竖 `1024x1536`；16:9 横 `1536x864`（精确输出，不裁） |
| **B · 手绘群像** | 多角色插画 / 动物图鉴 / 旅行团 / 百相图 | `fill_meta.py B --theme` | 2:3 竖 `1024x1536` |
| **C · 包装 Mockup** | 棚拍实物 + 编辑风单色油墨版面 | `fill_meta.py C` | 3:4 竖 `1152x1536` |
| **D · 叙事分镜** | 6–9 帧同角色连续漫剧/绘本（须串行出图） | `build_storyboard.py` | **必须** 4:7 竖 `1024x1792` |
| **E · 多格排版** | 精灵图 / 九宫格 / 邮票组 / 设定表（与 D 不混用） | `fill_meta.py E` | 按格数选 `1024x1024` / `1024x1280` / `1152x1536` |

其他常用精确尺寸：4:5 竖 `1024x1280`（小红书，顶部留白提至 35%）、1:1 方 `1024x1024`、3:2 横 `1536x1024`。豆包/即梦 2K 尺寸走 `jimeng.py --sizes`。

## 2. 默认工作流（生产模式，1 张直出）

- **生产配额**：默认出 1 张，不先出草稿对比；仅 `blocker` 允许 1 次定向重生（只改 1 项）。探索多风格（N=2–9，分批 ≤3）走 `explore.py`（见 `references/explore-mode.md`）。
- **步骤**：
  1. **编译出稿（默认模型直出全部文案）**：直接按 §3 槽位速查卡调 `fill_meta.py`（无需先跑 `--list` / `--help`）。**文字分级路由**：① 常规（英文/含 `M4`、`Step 5` 等型号数字主标题 + ≤10 字中文短句 + 英文小字，或 1–2 字 `--cn` 汉字巨字）一律由模型一次直出，保住字图光学与纸纹融合；② 长中文（>10 字或高笔画生僻字）仍由模型直出主标题，仅底部小字按需用 `compose_poster --mode hybrid`；③ `--canvas-only` 仅限用户明确要无字底图，或两轮直出仍崩坏时兜底，**禁作默认路线**。
  2. **报积分 → 出图**：调用 ImageGen；确需多张时并行发起（类型 D 除外）。
  3. **验收 → 展示 → 归档**：单次调用 `postcheck.py --auto-fix --json` 在单进程内存中完成平台署名清除（含纯留白填充与非纯白模型回退 + 自动导出 4x 裁片）、常规水印自动处理、白底偏暖归正、量测、文字带 2x 裁片与 `runs.csv` 记账；用 `show_widget` 内联展示；仅归档成品（路径先 `find` 再引用）。正式验收必传 `--note 'A/<风格>/<主题>/<主标题>'` 与 `--prompt <提示词.txt>`；无 `--note` 视为临时验图不写生产 `runs.csv`。
- **局部修字熔断**：仅当 2x 裁片见具体错字时，用 `swap_text.py` 单行手术替换（单图最多 2 次，禁刷屏调版式；主标题或整体版面不佳直接优化提示词重出 1 张）。

## 3. 高频命令与槽位速查卡（省去 `--list` 与 `--help`）

```bash
SKILL=~/.workbuddy/skills/taxue-imagegen   # 换宿主先确认目录
PY=${PY:-python3}                          # WorkBuddy 内置解释器带齐 numpy/PIL/cv2

# 1) 出稿（A 默认 7 必填槽：视觉风格 / 内容主题 / 表达意图 / 主体形象 / 英文主标题 / 中文短句 / 英文短句）
#    可选槽：比例(默认 2:3) / 背景色(默认明亮纯白)；N 与逐字列表自动推导
#    A --cn 必填 8 槽：视觉风格 / 风格三特点 / 内容主题 / 表达意图 / 主体形象 / 中文主标题 / 中文短句 / 微型句
#    A --variant wide 必填 6 槽：视觉风格 / 内容主题 / 表达意图 / 主体形象 / 英文主标题 / 英文短句（比例默认 16:9）
$PY "$SKILL/scripts/fill_meta.py" A --json '{"视觉风格":"...","内容主题":"...","表达意图":"...","主体形象":"...","英文主标题":"...","中文短句":"...","英文短句":"..."}' --out prompt.txt
#    也可逐项 --set KEY=VALUE；常用开关：--manpu(满铺) | --cn --script trad|simp | --variant interleave|wide|rules | --vertical-title | --canvas-only

# 2) 验收与确定性自动修复（单进程内存管道：去纯留白平台署名 + 常规水印自动门 + 白底偏暖归正 + 2x 裁片 + 记账）
$PY "$SKILL/scripts/postcheck.py" img.png --track A --top --text ok --auto-fix --json --note 'A/<风格>/<主题>/<主标题>' --prompt prompt.txt
$PY "$SKILL/scripts/postcheck.py" img.png --track E --expect-cells 9 --text ok --json

# 3) 确定性后处理（按需单跑，不花积分；原图不动，改完重跑 postcheck）
$PY "$SKILL/scripts/dewm_imprint.py" img.png --out _clean/ --zoom          # 平台署名「AI生成/WORKBUDDY」
$PY "$SKILL/scripts/paper_white.py" img.png                                # 白底泛黄归正（暖纸底加 --hex F4F1EA）
$PY "$SKILL/scripts/compose_poster.py" img.png --mode standard --title EN --cn 中文 --sub SUB --font-style sans|serif --erase-bottom --out out.png
$PY "$SKILL/scripts/swap_text.py" img.png --box x0,y0,x1,y1 --text 新文案 --accent-word 词 --protect x0,y0,x1,y1 --out out.png
```

其余按需脚本：`measure.py --grid`（对比拼图）、`pick_wm.py`（疑难水印四版选优）、`jimeng.py`（即梦 2K 换算）、`explore.py`（批量探索）、`build_storyboard.py`（类型 D）、`log_report.py`（读日志）、`calibrate_thresholds.py`（换模型重标阈值）。

## 4. 加载协议（按需读，一次并行，禁整读大文件）

| 场景 | 按需读取（未命中一律不读） |
|---|---|
| 类型 A 快速出图 | 本文件 + `fill_meta.py` / `postcheck.py` 输出（不读参考文档） |
| 类型 A 变体 / 满铺 / 已验证风格 / 演进追溯 | `references/poster-v5.md`（按节）；追溯历史才读 `references/poster-v5-history.md` |
| 类型 A 横版（H 系 3:2 / 复古宣传画 2.5:1） | `references/poster-horizontal-series.md`；精确复现某张按节读 `references/h-series-prompts.md` |
| 类型 B 自定义 / 主题 / 百相图 / 可数约束 | `references/crowd-illustration.md`；按需 `references/crowd-themes.md`、`references/countable-constraint-test.md`；百相图读 `references/crowd-100-faces-prompt-v2.md`（追溯差异才读 `references/crowd-100-faces-prompt-v1.md`） |
| 类型 C / D / E 规则与模板 | `references/packaging-editorial.md` / `references/storyboard.md` / `references/multigrid-layout.md` |
| 探索模式 / 画幅参数 / 后期换文案 | `references/explore-mode.md` / `references/size-and-params.md` / `references/text-swap.md` |
| 豆包或即梦 / 云端后处理 | `references/jimeng-env.md` / `references/cloud-postprocess.md` |
| 翻车排障（37 个坑，禁整读） | `references/pitfalls.md`（先查症状表再 `grep -n "^## 坑 "` 只读命中节） |
| 验收政策 / 阈值证据 / 版本史 | `sub-skills/verify/SKILL.md`、`sub-skills/verify/evidence.md`；查版本史按节读 `CHANGELOG.md` |

## 5. 出图后验收与阈值真源

> 完整判定政策见 `sub-skills/verify/SKILL.md`，样本依据见 `sub-skills/verify/evidence.md`。退出码：pass `0` / blocker `1` / pending `3` / 工具错 `4`。

| 指标 | A 海报 | B 群像 | C 包装 | D 分镜 | E 多格 | 处置 |
|---|---|---|---|---|---|---|
| `R-B`（白底偏暖） | `base≥240` 判 pending | 同 A | 不适用 | 叙事暖色豁免 | — | 跑 `paper_white.py`（不重生）；`base<240` 仅提示 `paper_warm_hint` |
| `sat`（饱和度） | 依风格 | `>70` 判 blocker | — | — | — | 唯一配色 blocker |
| `near%`（留白） | — | `near%<40` 仅提示 | — | — | — | 旧 `white%` blocker 已撤 |
| `top_dev` / `top_noise` | 仅诊断，不判 blocker | — | — | — | — | 看 `top_lf_std` + 目检裁片 |
| 尺寸 / 格数 | — | — | — | 必须 `1024x1792` | 须传 `--expect-cells` | 不符即 blocker |

- **水印双路**：常规水印走 `postcheck.py` 默认 `--wm auto`（`amp` 与 `R²` 双条件门控，高 `amp` 低 `R²` 判纹理误报不动手）；**平台署名**「AI生成 / WORKBUDDY」为 `wm_auto` 盲区，另跑 `dewm_imprint.py --zoom` 目检。原图永不覆盖，全部落 `_clean/`。
- **文字必检**：`--text` 不传恒为 `pending`；两轮仍错转 `swap_text.py` 或 `compose_poster.py`。

## 6. 跨类型硬规则与外围边界

1. **纸底禁色相词**：`warm / aged / faded / unbleached / vintage` 必致泛黄，质感只用纹理词（`fibre grain / laid lines / halftone`）。
2. **数值只锁防翻车项**：背景色、文字比例、顶部留白可锁；主体大小与尺度反差留模糊。
3. **用可数约束替百分比**：如角色数量下限、最大角色 ≤ 画幅 1/4，不用面积百分比。
4. **路径先 `find` 再引用**：归档会规范化连续下划线，禁凭记忆拼路径。
5. **元信息与文案物理分离**：权重或比例说明不与文案连写，防被画入画面。
6. **云端后处理（可选，见 `references/cloud-postprocess.md`）**：不默认启用，Agent 建议前须获用户同意并说明修改区域、代价与计费未实测；修完重跑 `postcheck.py`。
7. **豆包/即梦（见 `references/jimeng-env.md`）**：`jimeng.py` 仅换算 2K 尺寸，prompt 与 `fill_meta.py` 逐字节一致。
