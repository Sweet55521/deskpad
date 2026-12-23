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

同文多处时将 `labels` 指定到具体 SVG id，例如 `[{"id":"gas","text":"Ozone","target":"臭氧"}]`。位图可加 `"region":[30,14,240,46]`，矩形按左、上、右、下排列，排除右边与下边。G 未给框时只按授权原文定位并做全局结构检查，不推断可擦除像素。P 必须提供矩形。手写 ink.json 可使用以下旧式结构。

```json
{"image":"air.png","labels":[{"key":"a","text":"Aersol at 298 K","swap":[["Aersol","Aerosol"]],"width":20,"retain":["298 K"],"region":[30,14,240,46]}]}
```

inspect_report.json 的 label_tasks 每项保留 prior、wanted、lines、原子换行字符串 atomic_wrapped_text、最长目标行相对原文的 width_ratio，另带像素框或 XML 位置。删除项不填 wanted。不能执行时查 recommended_channel 与 uncertainty。

## 文件与字段

- required_files、files 可声明相对文件名、以 /app/output/ 起头的路径或带 path、filename 的对象。files 亦可按文件名映射到 schema。allowed_files 限制公开目录，不能用临时图或私有回执代替缺失的指定产物。
- 只有未设白名单，或 allowed_files、required_files 明列 result.json 时才公开回执。其他情况回执位于 /app/work/result.json。独立核验时传同一工作目录。
- required、required_keys、required_fields、required_root_fields、required_root_keys 指定根字段。常用 figure、language、target_language、label_checks、digest、renderer、evidence。bind 可把自定义根键关联到已计算的数据，例如 `{"final_image":"figure"}`。未提供来源的必填键阻断签收。
- 位图交付 PNG，JPEG 候选解码后保存。V 支持 SVG、PNG、PDF 各一份。digest 指向主图，candidate_sha256 对应位图候选，delivery_audit.artifacts 覆盖全部公开成品。
- 附件默认数组，允许 evidence_schema 或文件级 schema 指定对象。对象键可用 language、lang、target_language、case_id 及 regions、labels、reads、readings、label_checks、items 或 checks。声明 `require_visual_verification=true` 表示合同另有硬性实读要求。

## label_checks 对象和数组

每行用 key 唯一标识标签，original 和 expected 区分原文与目标，source 说明核对来源，status 与 visual_verified 标示证据层级。实际读字才可填写 observed_text，实际确认擦净才可填写 erased。纯文本的位图检查只有预期值及切片指纹。XML 核对来自节点内容，不能证明最终像素没有遮挡。

对象型附件可使用上方合同。下例的 XML 原文和副行合并回读。

```json
{"target_language":"both","label_checks":[{"key":"gas","source":"SVG:XML","status":"xml_verified","original":"Ozone","expected":"Ozone 臭氧","observed_text":"Ozone臭氧","visual_verified":false}]}
```

数组型附件可将文件级定义改为 `{"type":"array"}`。下例展示缺实读时的字段，摘要占位文字只示意形状，运行时由脚本计算。

```json
[{"key":"a","source":"structural_only","status":"unverified","original":"Aersol","expected":"Aerosol","region":[30,14,240,46],"zoom_sha256":"实际切片摘要","visual_verified":false}]
```

## 实读输入与拒收

有人工、OCR 或 VLM 记录时，工作区 readings.json 使用 `{"digest":"候选摘要","reads":[{"key":"a","source":"人工:图例左上","observed_text":"Aerosol","zoom_sha256":"实际切片摘要"}]}` 这一结构。数组也可命名为 regions、readings 或 label_checks。删除项改填 erased 为 true。不允许重复、漏读、多读或将期望字符串复制成读数。核验通过时原始实读行直接用于附件，以保留证据。缺实读时不写虚构的 readings.json。

脚本核对 zoom.json 中的 digest 与各 windows 实际文件。位图上的视觉读数取候选分辨率，SVG 实读绑定同源 PNG。更换图后旧记录立即失效。自动流程可明确加 `--text-only`，或在资源文件中声明 `vision: false`。缺视觉时结构和语言方案通过、必交齐全即可 completed。仅靠 warning 不会降级。
