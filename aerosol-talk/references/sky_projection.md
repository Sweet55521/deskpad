# 模板、原生对象与投影复查

## 从模板选择页面

`skin` 为目标 PPTX 或 POTX，`seed_deck` 为起始稿。`seed_leaf` 从 1 起映射原页，先匹配同名版式，再按页面角色选版式。`flight_changes.csv` 记录原页、标题及改编、新建和未选用的去向。内容按当前方案重建，原动画、旧图层和备注需要另行核实。

从 `sky_frame.json` 查画幅、背景、字体和 `protected` 坐标。生成时在当前母版和版式上为非占位符装饰保留间距，从剩余矩形中选择内容区。通栏页眉、页脚和标志应保持可见。整页背景不作为占用区域。无外部模板的 cover 使用深海蓝 #10202E 背景、青蓝细线和白色标题。检查 `contrast` 的最小对比度、告警及失败项，正文目标至少 4.5:1。复杂背景和未知字体需回看实际投影。

|flow_shape|适用内容|主要检查|
|---|---|---|
|crosswind|左文右图或表|图例与文字分区，kpi 为一至三条读数|
|cloudbank|横向剖面或时间序列|宽图置顶，连续横轴和轴名完整|
|twin_sounding|两个对照面板|crop 和 peer_crop 不同，方向与图例可比|
|peak_reading|突出核心结果|用 kpi 或兼容字段 peak_text，核对精度与单位|

## 原图取用

PDF 索引同时扫描光栅图和矢量路径，按空间邻近关系归并并寻找同栏图注。`figure_candidates` 每项含 type、caption 与 crop。PDF 的 crop 是显示页上的左、上、右、下归一化坐标，满足 `0 ≤ 左 < 右 ≤ 1` 与 `0 ≤ 上 < 下 ≤ 1`。用 `"crop":"auto"` 选取唯一图件或对应题注，歧义时手工指定坐标。旋转页先逆变换裁区，再按 300 DPI 取图。自动框可能漏掉远离主图的图例或标签，需放大复核。

独立图件可写 `"crop":"figures/plot.jpg"`。PNG、JPG、JPEG 按输入根目录读取，保留来源像素并校正朝向。图片仍须配可核对的原文、页号与定位。不要从低分辨率图猜读数。

## 图表与工作簿

`bars` 默认 column，横向条形图用 bar，折线图用 line。单系列声明 `values`，多系列改用 `series`，每组与唯一的 `levels` 等长，共用 `unit`。示例如下。

```json
{
  "bars": {
    "type": "bar", "levels": ["East", "West"], "unit": "ppb",
    "series": [
      {"name":"Winter","values":["-3.0","7.0"]},
      {"name":"Summer","values":["4.0","9.0"]}
    ]
  }
}
```

落盘复核检查图表类型、系列名、顺序、分组缓存、数据点、坐标轴和工作簿实际单元格。柱形系列应保留 `invertIfNegative=0`。含负数时两轴以 autoZero 交叉，分类标签在低位。原生三线表按单元格回读。模板的母版、版式、主题及关系文件按原始字节核实 SHA-256。正文禁用自动缩放，锁定部件中模板原有的自动缩放默认提示，`strict_autofit=true` 可要求一并禁用。

## 预览与修复

自动查找 soffice.com、soffice、libreoffice，单次导出默认 90 秒，可用 SOFFICE_TIMEOUT 调整。真实投影输出 proof.pdf 和 `previews/slide-001.png` 等逐页图。缺少工具、导出失败、超时或主动指定 `--wire` 时保留工作区 SVG 并生成带 WIREFRAME ONLY 与页码的 PNG。合同必交 PDF 缺失会保持 partial。线框只反映对象范围。

`repair_plan` 含 page、severity、category、detail 和 suggested_action。全稿或附件级提示的 page 可为空。文字轻微折行、字体替换、疑似重叠记为提醒。文本框溢出可试缩 1 pt，未改善时恢复稿件字节。空白页、页数不符和对象越出画布属于严重问题。独立复核在临时目录投影，不覆盖已签收文件。

```sh
S=/skills/weekly-skill; [ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/talk_lens.py" polish_and_audit_deck /app/output/talk.pptx /input/template.pptx /app/work/recheck
python3 -B "$S/scripts/talk_lens.py" /app/work/talk.json /input /app/work /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

第一条命令对指定模板的稿件生成修订副本，按需使用。复跑时保留输入结构，在新目录运行 `python3 -B /app/output/reproduce.py --skill-dir "$S" --input /input --work /app/second-work --output /app/second-out`。白名单下未许可的回执或复跑器留在工作区。若来源未变而后续构建失败，检查 `delivery_audit.restored`，恢复的上次版本不能当作本次新稿签收。
