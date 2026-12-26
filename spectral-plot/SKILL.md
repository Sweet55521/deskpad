---
name: spectral-plot
description: 从科研观测表和字段字典选择图型，绘制带双语图注、原始样本口径和可复算统计标注的出版图，重开矢量及像素稿核验。
---
# 从观测单位到期刊图版

## 先核实研究问题
1. 通读 /input/case.json、task.md、原表和字典，确认目标读者、比较对象和图版宽度。
2. 明确一行是一台仪器、一个时刻、一次独立观测还是一个已汇总统计量。
3. 核对变量、物理量纲、分组含义、时序和采样层级。保留原始编号中的前导零。
4. 确认未检出、缺测、无效读数和真实零值的定义。不可把缺测或检出限当成实测零。
5. 选择唯一原始数据表。CSV 与 SQLite 若是同一批观测的副本，不得合并增加样本量。

## 从容器运行
容器技能目录为 /skills/weekly-skill。本地测试时把 S 改为本包根目录，并指定三个相互独立的数据目录。
```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=/app/submission
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/trace_palette.py" wind-rose --input /input --work /app/work
python3 -B "$S/scripts/trace_palette.py" --auto --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/print_probe.py" /app/work/ink.json /input /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```
- 若 `result.json` 中 `output_contract_check.needs_agent_mapping` 非空，把核定补充字段写入 `/app/work/contract_values.json` 后执行 `python3 -B "$S/scripts/trace_palette.py" --input /input --work /app/work --output /app/output --finalize-values /app/work/contract_values.json` 完成原子签收（确认 `contract_valid: true`、`status: "completed"`）。
- 也可先运行 `python3 -B "$S/scripts/trace_palette.py" digest --input /input --work /app/work` 盘点空目录或合同必填键。
- 第一行命令读原表并给出图型建议。查看 /app/work/wind_rose.json 的列角色、依据和排除理由。
- 第二行依据任务、合同和实际列值生成 /app/work/ink.json，完成绘图及首轮核验。
- 第三行重开现有图件、按原表复算。第四行核对交付文件、合同字段和摘要。
- 命令退出 0 表示本步成功。主命令退出 2 时查 uncertainty，独立核验非零时停止交付。
- /input 只读。样式试稿留在工作区，/app/output 按本次任务独立分配。

## 定列与定图型
- dictionary.json、data_dictionary.json、codebook.json、dictionary.csv 或字典.csv 提供列角色。
- case.json 的 dictionary 可覆盖文件中的定义。字典优先于列名和数值分布的自动推断。
- 区分 continuous、nominal、ordinal、time、identifier，核实整数编码的站型是否为名义类别。
- 先读推荐理由，再结合真实研究问题在 plot 中指定 view。画像不替代研究设计。
- compare 用独立组均值柱，基线严格取零。负读数向下，误差定义必须有依据。
- spread 用中位数、四分位数和 1.5 IQR 规则下的须，保留离群点。
- shear 用小提琴图说明分布形态，至少需要两个不同读数。小样本不能据此宣称多峰。
- bins 用频数直方图，cloud_bins 控制分箱，核对横轴量纲和每组纳入数。
- relation 用同一行的连续变量对画散点，wind_fit 控制是否拟合回归线和均值置信带。
- trend 按时间排序，支持数值或 ISO 日期时间。同层同一时刻重复时先明确汇总规则。
- strata 展示互斥且可加总的非负组分。isotherm 展示有明确分格的热图。
- 后两类均需 layer，要求每个横轴类别与每个层的组合恰有一项有效值。
- 禁止给无序类别强加时间方向，禁止用饼图掩盖不明确的总体分母。

## 固定方案
- 若列名、单位或图型仍不明确，使用包内 sky_window.json 起草自己的 /app/work/ink.json。
- 指定 dataset 相对输入根目录的路径，SQLite 另给 db_table，必须使用合并 WAL 后的一致快照。
- abscissa 和 ordinate 填横、纵轴原始列名，xunit 和 yunit 填实际单位或类别含义。
- missing_codes 明示源表缺测码。单个分图仅排除该图所需列不完整的行。
- layer 用于连续图的分层或网格的行维度。分组比较、箱线及小提琴图的组别由横轴给出。
- 多图使用 air_panels 追加变量或图型覆盖项，每个分图分别指定所需的误差、分层与检验。
- 使用显式方案时以这一命令代替自动绘图，仍需执行后续核验。
```sh
S=/skills/weekly-skill
python3 -B "$S/scripts/trace_palette.py" /app/work/ink.json /input /app/output
```

## 误差与推断红线
- compare 的 whisker 可选 SD、SEM 或 CI95，分别表示样本标准差、均值标准误和均值的 95% t 区间。
- 其他图型省略 whisker。单观测组不画不可估计的误差棒，零方差不放大误差。
- 只对独立分组比较启用 front_test。重复测量、同站多时次或成对数据先明确分析单元。
- front_test 为 auto 时先做各组 Shapiro–Wilk 和中位数 Levene 诊断，front_alpha 缺省为 0.05。
- 两组可按前提选择 Student t、Welch t 或 Mann–Whitney U。
- 多组使用 ANOVA 与 Tukey HSD，或 Kruskal–Wallis 与经 Holm 校正的 Dunn 检验。
- 任一组 n < 3 或有恒定组时只做描述，图注列明未检验原因。不得目测差异添加星号。
- 核对方法、组别顺序、总体与组对 p、alpha、星号和双语图注，区分分布比较和均值比较。
- 散点置信带对应线性均值响应，不能解释为单次观测的预测范围，相关关系也不支持因果归因。

## 出版与复查
- column_inches 可选单栏 3.3–3.5 英寸或双栏 7 英寸。常规绘图使用 Matplotlib 非交互后端。
- Okabe–Ito 色彩配合填纹或点形，检查灰度下难以区分的组。热图使用顺序色标。
- 超过八类时复查标签旋转角度和字号。分图按 A、B 顺序加粗标记，单页最多八个分图。
- PDF 使用 TrueType 字体，SVG 保留可编辑文字并嵌入字体子集。PNG 默认 320 DPI。
- 重开 PNG 查尺寸、分辨率、空白与边墨，重开单页 PDF 查文字边界、叠印和矢量图元。
- 查看 soundings 的分图 N、均值、缺测和检验结果。每幅图与独立图注、明细表须同口径。
- 保存 sky_proof.md、radiance_rows.csv、sky_return.py 和 result.json，供复查和在新目录复跑。
- 任一分图未通过，整份交付保持 partial。回退到上次核验稿也须说明本次未完成。

## 故障降级
|情况|处理|
|---|---|
|字段不唯一、单位未说明|按原始字典填显式方案，禁止猜测专业单位|
|缺字体、警告、图注或边墨异常|核查字体覆盖和版面，缩短有授权的标签或分面，重新验图|
|图型与数据冲突|退回画像核对组别、时序或分母，禁止补点、补零和隐式聚合|
|缺绘图或统计依赖|保留能计算的证据与错误说明，缺必交图件时不签收|

## 时间预算与细则
- 总预算 64 轮或 900 秒。前 10 轮核实字典与研究问题，中段约 35 轮完成统计与首稿。
- 预留约 15 轮独立核验及版面调整，最后核对文件清单和未决项。
- 对照 references/sky_roles.md 确定图型与推断，按 references/print_window.md 复核图件和交付。

## 特定合同
- 仅当输入有 layout.json 或合同明确限定根坐标、viewBox、节点标识或禁用属性时，改用纯 XML SVG 并同源导出 PDF 与 PNG。
- 此路径不追加多分图或显著性图层。若有 allowed_files，未许可证据保留工作区，复核时同时保留原方案。
