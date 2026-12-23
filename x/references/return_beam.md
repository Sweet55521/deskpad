# 来源复查、复跑与异常定位

## 用独立进程重验

在容器中运行以下命令。本地将 S 改成本包根目录。

```sh
S=/skills/weekly-skill
python3 -B "$S/scripts/frame_bailiff.py" --sonde-return --input /input --work /app/work --output /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
python3 -B /app/output/drift_reflight.py --skill-dir "$S" --input /input --work /app/return-work --output /app/return-output
```

白名单不允许公开复跑器时，第三个命令的脚本路径改成 /app/work/drift_reflight.py。二次验真默认取 /app/work/fit.json，另存方案用 --drift-plan 指向实际清单。工作区的方案必须与验收摘要对应。原件、工作区、交付目录不可重合。

## 定位原则

1. 查 result.json 的 status、uncertainty 和 delivery_audit。all_present 指合同齐备，单独出现不能证明已渲染通过。
2. 对照 windward_review.md 逐页改动说明与 cloud_layers.csv 的缩放、局部移动、清理数量、正文对比度、图片比例误差、页 XML 摘要。空的图片误差代表该页无图片。
3. 查 stratus_profile.json 的 template_parts 与 sounding_trace。air_text 和 wind_note 分别从实际形状、表格和讲稿中取得。冻结页从源稿另取原文、原图和图表指纹。radar_echo 从同一 PDF 新裁一次，与媒体部件对比。
4. 独立核验重新打开已落盘稿件，逐页核对实际文字、备注、原生图表与原始文件，再用隔离配置目录导出全新 PDF。页数必须一致，文本提取折叠空白和等价负号，已匹配的同名短语逐次扣除。
5. 末尾空白、PDF 连字、字形替代、旋转或多栏顺序可能造成差异。先查 projection.pdf 和 screen-页号.png，再检查目标机字体，禁止直接豁免未匹配项。照片中的文字无法通过文本提取独立核对。
6. 已验收版本再次执行失败时，检查 delivery_audit.restored。仅当前原始输入与上次记录一致时才可恢复已核验成品。换过模板、论文或合同需重新建立证据链。
