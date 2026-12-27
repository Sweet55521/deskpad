# stratus-fit

将既有学术 PPTX 或具有可读文字层的 PDF 迁入指定 PPTX 模板。先在输入目录核准来源，再用同一组来源复查实际导出的演示文稿。旧稿可按页锁定文字、媒体与原生图表，论文页可按物理页面核查连续摘录、讲稿和裁图。

## 安装和离线试跑

使用 Python 3.10 或更高版本。安装 LibreOffice 并让 soffice 位于命令搜索路径，另安装稿件使用的中西文字体。安装 Python 依赖后即可断网试跑。容器使用以下挂载点，本地把 S 改成本包根目录。

```sh
for S in "${SKILL_DIR:-/skills/stratus-fit}" /skills/weekly-skill /app/submission/stratus-fit /app/submission .
do
  [ -f "$S/scripts/layout_compass.py" ] && break
done
python3 -B -m pip install python-pptx Pillow "PyMuPDF>=1.24.2"
python3 -B "$S/examples/minimal-demo/run_demo.py"
python3 -B -m unittest discover -s "$S/tests" -v
```

在包根运行 `python3 -B checks/fault_probes.py`。离线合成护栏探针核对 ppm 与 ppb 混淆、母版关系漂移、图件拉伸和保留页读数篡改，另查缺件盘点、开放合同补值与重跑、条纹表格白字、冻结装饰局部相交和未改页像素退化，共 9 项。结果不代表官方分数。

示例在系统临时目录创建源稿、模板和两套输出。它检查模板指纹、逐页证据、LibreOffice 实际渲染和独立复跑，退出后自动清理。

## 准备目录

|位置|内容|
|---|---|
|/input|只读模板及旧稿或论文，可选 case.json、task.md 和本地图片|
|/app/work|fit.json、原稿备份、分页抽取、投影 PDF 与逐页检查图|
|/app/output|成稿、逐页摘要、改动说明、复跑器和回执|

旧稿案例在 case 中写 `"canvas":"template.pptx","prior":"source.pptx"`。论文案例将 [方案草稿](sounding_plan.json) 的文件名、摘录和逐页文案换成真实来源，可直接把这些键放入 case，或另存到工作区 fit.json。禁止把示例观测值用作真实结论。

```sh
for S in "${SKILL_DIR:-/skills/stratus-fit}" /skills/weekly-skill /app/submission/stratus-fit /app/submission .
do
  [ -f "$S/scripts/layout_compass.py" ] && break
done
python3 -B "$S/scripts/layout_compass.py" digest --input /input --work /app/work
cp /app/work/fit.starter.json /app/work/fit.json
```

盘点只写工作区。阅读已有的任务说明、合同和论文或原稿，将逐页依据与修订指令写入 fit.json。仅在题面明确要求原样整册迁移且不删改内容时，可保留 `slides: []`。

```sh
for S in "${SKILL_DIR:-/skills/stratus-fit}" /skills/weekly-skill /app/submission/stratus-fit /app/submission .
do
  [ -f "$S/scripts/layout_compass.py" ] && break
done
python3 -B "$S/scripts/layout_compass.py" build /app/work/fit.json /input /app/work /app/output
python3 -B "$S/scripts/frame_bailiff.py" --sonde-return --input /input --work /app/work --output /app/output
```

只有开放合同中的 `output_contract_check.needs_agent_mapping` 仍有缺项时，才将实算字段保存为 JSON 对象，给构建命令追加 `--finalize-values /app/work/contract_values.json`。复核会独立回查成品、来源和附件，普通提醒见 warnings。

## 命令与结果

|命令|返回 0|返回 2|
|---|---|---|
|layout_compass.py|迁移与核对完成，查 warnings 确认实投是否可用|查 uncertainty、源文或投影问题|
|frame_bailiff.py --sonde-return|二次读取原件，重验稿件和可用的投影|方案、页数、投影、出处或字节不符|
|flight_io.py|源件和交付件摘要与回执相符|文件或合同不符|

无白名单时，除成稿和 result.json 外还交付 stratus_profile.json、cloud_layers.csv、windward_review.md、speaker_notes.md、evidence_map.json、reproduce.py。实投成功后交付 proof.pdf 与 previews/slide-001.png 起的逐页图。缺渲染器仅作提示，合同强制要求的投影件缺失时不能完成。白名单下未获许可的文件只留工作区，第二次核查时须使用原工作目录。合同规定的文件名优先。

[科学来源与版式](references/airmass_binding.md) · [视觉检查](references/radiance_limits.md) · [复核与排障](references/return_beam.md) · [评审路线](REVIEWER_GUIDE.md) · [MIT 许可](LICENSE.txt)
