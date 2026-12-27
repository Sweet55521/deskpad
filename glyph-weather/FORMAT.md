# 输入、交付合同与文字核验

## 输入最小集

在 /input 放置带 case_id 的 case.json、唯一原图和改字依据。任务正文来自 task.md，缺少时取 case 的 task。可另放 terms.json 字典、含 source 和 target 列的 CSV 或 Markdown 表格。同一原文的词表译法须一致。受保护词的定点例外写在对应标签上。

```json
{
  "case_id": "air-17",
  "image": "source.svg",
  "target_language": "both",
  "terms": {"Ozone": "臭氧"},
  "output_contract": {
    "allowed_files": ["panel.svg", "audit.json"],
    "required_files": ["panel.svg", "audit.json"],
    "required_fields": ["figure", "target_language", "label_checks"],
    "files": {"audit.json": {"type": "object", "fields": ["target_language", "label_checks"]}}
  }
}
```

同文多处时将 `labels` 指定到具体 SVG id，例如 `[{"id":"gas","text":"Ozone","target":"臭氧"}]`。位图可加 `"region":[30,14,240,46]`，矩形按左、上、右、下排列，排除右边与下边。G 未给框时按授权原文定位，全图审计后按实际差分聚簇，不推断可擦除像素。P 必须提供矩形。手写 ink.json 可使用以下旧式结构。

```json
{"image":"air.png","labels":[{"key":"a","text":"Aersol at 298 K","swap":[["Aersol","Aerosol"]],"width":20,"retain":["298 K"],"region":[30,14,240,46]}]}
```

为流程图每处同名节点分配独立的 `id` 和 `box`。可用 `panel_anchor` 指明面板和邻近图元。保护项写成 `{"id":"analysis","source_text":"ERA5","action":"retain","box":[12,20,74,42]}`，也可设 `retain_only: true`。保留项参与核验，不下发替换。任务明确允许修改某一处保护词时，同时提供 `override_protected: true`、`target_text` 和锚点或框。`scoped_overrides` 只豁免该位置。确认缺席的词标 `not_in_figure: true`，仅入台账。

inspect_report.json 的 label_tasks 每项保留 prior、wanted、lines、原子换行字符串 atomic_wrapped_text、最长目标行相对原文的 width_ratio，另带像素框或 XML 位置。删除项不填 wanted。不能执行时查 recommended_channel 与 uncertainty。

## 文件与字段

- required_files、files 可声明相对文件名、以 /app/output/ 起头的路径或带 path、filename 的对象。files 亦可按文件名映射到 schema。allowed_files 限制公开目录，不能用临时图或私有回执代替缺失的指定产物。
- 只有未设白名单，或 allowed_files、required_files 明列 result.json 时才公开回执。其他情况回执位于 /app/work/result.json。独立核验时传同一工作目录。
- required、required_keys、required_fields、required_root_fields、required_root_keys 指定根字段。常用 figure、language、target_language、label_checks、digest、renderer、evidence。bind 可把自定义根键关联到已计算的数据，例如 `{"final_image":"figure"}`。未提供来源的必填键阻断签收。
- 位图交付 PNG，JPEG 候选解码后保存。V 支持 SVG、PNG、PDF 各一份。digest 指向主图，candidate_sha256 对应位图候选，delivery_audit.artifacts 覆盖全部公开成品。
- 默认 labels_check.json 含 case_id、scenario、target_language、all_verified、visual_verified、total_labels、verified_count、pixel_audit、blocking_defects、labels。明确指定的数组或对象 schema 优先。对象键可用 language、lang、target_language、case_id 及 regions、labels、reads、readings、label_checks、items 或 checks。声明 `require_visual_verification=true` 表示合同另有硬性实读要求。
- 嵌套路径可直接声明为 `{"figure":{"type":"path","value":"plates/air.png","required":true},"labels_check":{"type":"path","value":"audit/labels.json","required":true}}`。仅在允许的目录内写入，回执使用相对路径。
- sources 和 artifacts 将相对文件名映射到 SHA-256。change_record 记录标签、通道、回贴框和补值字段。uncertainty 记录阻断项，warnings 单列提醒。
- 自定义必填键见 output_contract_check.needs_agent_mapping。将算出的字段写入独立 JSON 对象，执行 `python3 -B scripts/flight_io.py --finalize-values /app/work/values.json`。输入或成品已变、试图覆盖实读结论时拒绝补值。

## 逐项核验字段

`label_checks` 的每行含 `label_id`、`source_text`、`expected_text`、`action` 和 `status`。动作分别为替换 `replace`、删除 `erase`、原样保留 `retain`、缺席跳过 `absent_skip`。只有前三类需要实读。

- `sent_text` 记录计划下发或实际排印的文字。`observed_text` 仅来自独立像素实读或 `SVG:XML` 回读。擦除由 `erased` 确认。
- `verification_basis` 区分 `pixel_reading`、`svg_xml`、`edit_request`、`pillow_typeset` 和 `declared_absent`。只有 `passed` 行计入 `verified_count`。
- 默认位图流程缺少实读时，未读行的 `actual_text` 为 `null`，状态为 `unverified`。自填核对文件不能替代实读。下面是数组型附件（`{"type":"array"}`）中的一行节选。

```json
[{"label_id":"a","action":"replace","source_text":"Aersol","expected_text":"Aerosol","sent_text":"Aerosol","actual_text":null,"status":"unverified","visual_verified":false}]
```

## 盲读与摘要绑定

用最终交付时的参数运行 `reading_gate.py --preview-only`，再把 `/app/work/readings.template.json` 复制为同目录的 `readings.json`。预览和正常位图核验都会刷新模板和 `zoom.json`。模板不含目标答案，逐项保留 `key`、`action`、`source` 和 `zoom_sha256`。

```json
{"digest":"候选图摘要","delivery_sha256":"交付图摘要","reads":[{"key":"a","action":"replace","source":"VLM:crop","zoom_sha256":"本版切片摘要","observed_text":null},{"key":"b","action":"erase","source":"VLM:crop","zoom_sha256":"本版切片摘要","erased":null}]}
```

按 `zoom.json` 逐一打开 3× 交付切片，先读后对照。用三联图检查笔画、擦除和穿框等值线，宽幅图还要复查 `crops/margin-left-3x.png` 与 `crops/margin-right-3x.png`。在副本里仅填写所见的 `observed_text` 或 `erased`，再去掉 `--preview-only` 运行。人工、OCR 或 VLM 记录须注明真实来源。漏读、重复或多填的记录均拒收。保留词须与原文逐字相同。若删除项未确认擦净或仍读到文字，核验会指出对应的标签。

`digest` 绑定候选，`delivery_sha256` 绑定交付图。JPEG 转码或局部回贴后，旧候选摘要本身不足以签收。保留最终图及每张切片的摘要，换图后重新预览和实读。SVG 的像素实读绑定同源 PNG。

## 位图审计与状态

G 默认交付整幅编辑结果。仅在能力范围允许时显式加 `--composite` 或在方案中设 `composite: true` 请求局部回贴。预览和交付使用相同选项。核验以实际交付像素为准。

- 逐框检查漏改、保留区变动、删除残墨及穿框线断裂。宽高比至少 1.8 的图，比例漂移超过 2% 提醒。所有图超过 5% 或 `grid_corr < 0.65` 均拒收。
- 有 Pillow 且所有替换、删除项均有框时，检查目标框外扩 2 px 以外的变化。回贴图、P 与 G+P 严查色差超过 12 的至少 16 像素连通簇。整幅 G 在双向 ±2 px 邻域排除轻微抖动，按残差超过 45 的实际像素计数，至少 24 个成簇才拦截。
- `blocking_defects` 非空时，受影响标签为 `failed`，回执为 `needs_review`，原因见 `uncertainty`。默认位图缺少独立实读且 OCR 未能全部匹配时也须复核。两种情况下均保留可交付图和核验文件，`all_verified` 与 `visual_verified` 均为 `false`。
- 明确无视觉能力（如 `--text-only` 或 `vision: false`）且未取得实读时，`actual_text` 可沿用下发或排印文字，`visual_verified` 仍为 `false`。只有语义、结构和交付合同均通过且合同未强制实读时才可 `completed`。文件或必填字段缺失可导致 `partial`。
