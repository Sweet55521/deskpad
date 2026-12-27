---
name: aerosol-talk
description: 将大气观测及其他学科论文编排为可编辑的中英文学术 PPTX，支持指定模板和起始稿，逐页复核证据、图表、推导、讲稿与投影。
---

# 用论文证据组织限时汇报

## 1. 盘点原件，核定逐页方案

```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/claim_stage.py" digest --input /input --work /app/work
```

以下命令在同一 shell 运行。制稿需 python-pptx 与 Pillow，读取 PDF 需 PyMuPDF。保留只读原件与独立的工作区、交付区。

通读 `/input/task.md`、`case.json`、论文与附件。盘点只写工作区。对照 `digest.md` 和 `column_air.json` 核实每页正文、图注、图框及不可读材料。`brief_constraints` 提供听众、语言、页数、时长与文件名提示。结构化约束见 case、output_contract、constraints。每页建议用时与总时长分开处理。

审阅 `talk.starter.json`，按研究问题、方法、核心发现、适用边界重写为 `/app/work/talk.json`。根据听众取舍技术细节，直接回查原件，禁止把自动摘录或示例数据直接交付。已有精修稿时保留原稿。以下单页示例可用于对应的晴空臭氧材料。

```json
{
  "paper": "ridge.txt",
  "language": "zh",
  "seconds": 50,
  "slides": [{
    "role": "result",
    "point": "晴空下东西两区的臭氧异常量符号相反",
    "facts": ["东区为负，西区为正"],
    "kpi": ["East -3 ppb", "West 7 ppb"],
    "leaf": 1,
    "cite": "Fig. 1",
    "quote": "Fig. 1 Ozone anomalies: East -3 and West 7 ppb under clear skies.",
    "air_limit": "仅适用于晴空观测",
    "bars": {"levels": ["East", "West"], "values": [-3, 7], "unit": "ppb"},
    "speech": {
      "signal": "先看零轴，再比较两个观测区偏离参考值的方向。",
      "horizon": "要判断多云天气是否也有这一差异，还需独立观测。"
    }
  }]
}
```

- `paper`、`skin`、`seed_deck` 相对输入根目录。用 `skin` 指定 PPTX 或 POTX 模板，`seed_deck` 指定起始稿，`seed_leaf` 关联原页。检查 `sky_frame.json` 中的画幅、字体和装饰区。
- 每页用一句 `point` 陈述发现，`facts` 最多五条。封面 `cover` 不写案例号。实测用 `result`，示意用 `diagram` 并标明 [Schematic]。引用前人结果用 `prior`，`credit` 写引文中的作者或作者列表。
- `leaf` 从 1 起按物理页计数。`quote` 逐字摘取同页连续原文，保留正负号、有效位数、单位、样本和限定条件。`cite` 可写章节名、图表号或复合定位。`air_limit` 可翻译，严守未验证范围、显著性与统计口径。
- `confidence_band` 区分 direct 与 derived。推导量用 `drift_math` 声明 readings、rule、answer 和 unit。跨页操作数补 leaf 与 quote。见[计算与证据规则](references/column_budget.md)和[双页方案](plume_course.json)。
- `language` 取 zh 或 en，缺省参考任务与原文。`speech` 可用单段文字，或用 launch、signal、horizon、questions 中任意非空组合。补充解释、局限与问答，避免复读标题。各页 `clock` 为正整数秒，未填页均分 `seconds` 的剩余时间。

## 2. 构建可编辑稿件

```sh
python3 -B "$S/scripts/claim_stage.py" build /app/work/talk.json /input /app/work /app/output
```

`flow_shape` 可选 crosswind 左右图文、cloudbank 上图下文、twin_sounding 双图或 peak_reading 突出读数。左右图文页可加一至三项 `kpi`。同页主证据三选一。

- `crop` 用 auto、显示页归一化矩形 [左,上,右,下] 或独立图片相对路径。PDF 图件按 300 DPI 裁取，双图另填 `peer_crop`。从 `figure_candidates` 取坐标，核对图例、轴名和面板。
- `bars` 支持 column、bar、line。单系列写 values，多系列写 2–4 组含 name 与 values 的 series，共用 levels 和 unit。
- `grid` 使用含表头的等宽字符串矩阵。译名表保留原组序、编号与单位，检查每一行是否对应正确主体。

## 3. 独立复核与交付

```sh
python3 -B "$S/scripts/talk_lens.py" /app/work/talk.json /input /app/work /app/output
```

对照 `evidence_map.json`、`speaker_notes.md` 和 `flight_changes.csv` 检查原文、备注及改编去向。重开稿件核对母版字节、三线表、图表缓存与内嵌工作簿。正文与背景对比度目标至少 4.5:1。

原文无法确认的数值留待补证。切勿按柱高猜测读数、将单个样本改写成均值，或把局部关联扩展成普遍因果。若图注归属不清，回看实际页面，手工指定裁区。

查看 `result.json` 的 warnings、repair_plan、pacing_audit、storyline_audit 和 uncertainty。逐页审阅 proof.pdf 与 previews。标有 WIREFRAME ONLY 的 PNG 只能检查结构，合同必交 PDF 时须完成真实导出。按 allowed_files 发布，缺少自定义字段时核算后用 `--finalize-values` 补值。确认 status 为 completed 且 contract_valid 为 true。详见[投影与交付](references/sky_projection.md)。
