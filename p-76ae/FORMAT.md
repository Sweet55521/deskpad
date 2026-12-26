# 输入、交付合同与文字核验

## 输入最小集

在 /input 放置带 case_id 的 case.json、唯一原图和改字依据。任务正文来自 task.md，缺少时取 case 的 task。可另放 terms.json 字典、含 source 和 target 列的 CSV 或 Markdown 表格。同一原文的目标值必须一致。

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

inspect_report.json 的 label_tasks 每项保留 prior、wanted、lines、原子换行字符串 atomic_wrapped_text、最长目标行相对原文的 width_ratio，另带像素框或 XML 位置。删除项不填 wanted。不能执行时查 recommended_channel 与 uncertainty。

## 文件与字段

- required_files、files 可声明相对文件名、以 /app/output/ 起头的路径或带 path、filename 的对象。files 亦可按文件名映射到 schema。allowed_files 限制公开目录，不能用临时图或私有回执代替缺失的指定产物。
- 只有未设白名单，或 allowed_files、required_files 明列 result.json 时才公开回执。其他情况回执位于 /app/work/result.json。独立核验时传同一工作目录。
- required、required_keys、required_fields、required_root_fields、required_root_keys 指定根字段。常用 figure、language、target_language、label_checks、digest、renderer、evidence。bind 可把自定义根键关联到已计算的数据，例如 `{"final_image":"figure"}`。未提供来源的必填键阻断签收。
- 位图交付 PNG，JPEG 候选解码后保存。V 支持 SVG、PNG、PDF 各一份。digest 指向主图，candidate_sha256 对应位图候选，delivery_audit.artifacts 覆盖全部公开成品。
- 默认 labels_check.json 含 case_id、scenario、target_language、all_verified、visual_verified、total_labels、verified_count、pixel_audit、labels。明确指定的数组或对象 schema 优先。对象键可用 language、lang、target_language、case_id 及 regions、labels、reads、readings、label_checks、items 或 checks。声明 `require_visual_verification=true` 表示合同另有硬性实读要求。

- 嵌套路径可直接声明为 `{"figure":{"type":"path","value":"plates/air.png","required":true},"labels_check":{"type":"path","value":"audit/labels.json","required":true}}`。仅在允许的目录内写入，回执使用相对路径。
- sources 和 artifacts 将相对文件名映射到 SHA-256。change_record 记录标签、通道、回贴框和补值字段。uncertainty 记录阻断项，warnings 单列提醒。
- 自定义必填键见 output_contract_check.needs_agent_mapping。将算出的字段写入独立 JSON 对象，执行 `python3 -B scripts/flight_io.py --finalize-values /app/work/values.json`。输入或成品已变、试图覆盖实读结论时拒绝补值。

## label_checks 对象和数组

逐条记录 label_id、source_text、expected_text、actual_text 和 status。actual_text 在 G 取下发清单，在 V 取 XML 回读，有实读时取记录中的读数，删除项为空串。verification_basis 区分 edit_request、svg_xml 和 pixel_reading。语义核对通过的条目计入 verified_count，全部通过才有 all_verified=true。visual_verified 单独表明是否有绑定当前像素的读数，不从通过数推断。

对象型附件可使用上方合同。下例的 XML 原文和副行合并回读。

```json
{"target_language":"both","label_checks":[{"label_id":"gas","verification_basis":"svg_xml","status":"passed","source_text":"Ozone","expected_text":"Ozone 臭氧","actual_text":"Ozone臭氧","visual_verified":false}]}
```

数组型附件可将文件级定义改为 `{"type":"array"}`。下例节选仅有下发清单时的语义字段。

```json
[{"label_id":"a","verification_basis":"edit_request","status":"passed","source_text":"Aersol","expected_text":"Aerosol","actual_text":"Aerosol","visual_verified":false}]
```

## 实读输入与拒收

有人工、OCR 或 VLM 记录时，工作区 readings.json 使用 `{"digest":"候选摘要","reads":[{"key":"a","source":"人工:图例左上","observed_text":"Aerosol","zoom_sha256":"实际切片摘要"}]}` 这一结构。数组也可命名为 regions、readings 或 label_checks。删除项改填 erased 为 true。不允许重复、漏读、多读或将期望字符串复制成读数。核验通过时保留原始证据字段。缺实读时不写虚构的 readings.json。

脚本核对 zoom.json 中的 digest 与各 windows 实际文件。交付时使用终图像素制作切片，delivery_sha256 绑定终图，digest 绑定候选，SVG 实读绑定同源 PNG。更换图后旧记录立即失效。自动流程可明确加 `--text-only`，或在资源文件中声明 `vision: false`。G 通道缺视觉时，结构和语言方案通过、必交齐全即可 completed。工作区 audit_report.json 单独记录缺 OCR 的提醒。P 通道产物标 partial，D 通道标 needs_review 并说明原因。
