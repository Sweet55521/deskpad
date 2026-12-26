# isobar-series

面向有原始 SVG、术语表和真实节点关系的科研图件。可以统一旧图、按站点拓扑新建可编辑图、锁定既有风格增补新图，以及登记并核验平台模型返回的图件。工具不包含远程模型或外部素材下载器。

## 安装与试跑

建议 Python 3.10 以上。XML、CSS、色值、拓扑和几何核查使用标准库。推荐安装 PyMuPDF 与 Pillow，后者同时用于 PNG/JPEG 回填。CairoSVG、resvg-py 和系统命令 rsvg-convert 是可选渲染后备。运行示例和单测不需联网。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B -m pip install PyMuPDF Pillow
python3 -B checks/fault_probes.py
python3 -B "$S/examples/minimal-demo/run_demo.py"
python3 -B -m unittest discover -s "$S/tests" -v
```

本地将 S 改成包根目录即可。在已有环境可跳过安装。演示动态构造两幅图和风向标素材，再按配置创建第三幅，校验三处素材引用并在第二套临时目录重新生成整组图件。

在包根运行的六项离线合成护栏探针覆盖海风方向反转、跨片段术语二次替换、站标重涂、站点坐标漂移、空目录探底及缺键补值重跑。全通过时打印 `FAULT PROBES: 6/6 passed`，非官方分数。

## 真实任务

输入目录只读。放置 case.json、原始 SVG、可选 task.md、style.json、terms.csv 和 assets_map.json。用独立的 /app/work 保存计划、预览及回填，用 /app/output 接收本次交付。多图存在歧义时使用 [方案草稿](station_transect.json)，显式列出 panels 和目标文件名。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B "$S/scripts/vector_dye.py" digest --input /input --work /app/work
# 查看 digest.md，按原稿和任务核定 plan.starter.json 并另存为 isobars.json
python3 -B "$S/scripts/vector_dye.py" /app/work/isobars.json /input /app/output
python3 -B "$S/scripts/motif_guard.py" /app/work/isobars.json /input /app/output
python3 -B "$S/scripts/flight_io.py" /input /app/output --work /app/work
```

探底即使缺输入也返回 0，需检查工作区摘要。复核图件后如仅缺 output_contract_check.needs_agent_mapping 所列字段，给最后一条命令追加 `--finalize-values /app/work/contract_values.json`，使用实测值补齐后再验。

|步骤|退出 0|退出 2|
|---|---|---|
|vector_dye.py|逐图改写与自检完成|输入有误、缺交、裁边、重叠或素材核查失败|
|motif_guard.py|从源图和配置复核成稿|图元、词频、预览、计数、回执或清单漂移|
|flight_io.py|合同、原件与交件摘要一致|有遗漏或磁盘内容变化|

## 结果在哪里

也可指定 `--spec /app/work/isobars.json --input /input --output /app/output`。显式方案优先。非必交预览缺少渲染器、边距偏小只提示 warnings，真实图元越界、遮挡或素材数不符仍阻断。

无白名单时，公开目录包含 SVG 系列、style.json、assets_map.json、front_lexicon.csv、isobar_index.json、isobar_watch.csv、synoptic_brief.md、rewind_isobars.py 和 result.json。限制公开目录时未许可附件转入工作区。预览通常在 /app/work/vector-review 下。缺图时先看 /app/work/squall_call.json。若修改方案，请重跑处理与两道核验。

复跑命令使用原始只读输入和全新目录。若脚本在工作区，按实际位置修改命令中的脚本路径。

```sh
S=/skills/weekly-skill
[ -d "$S/scripts" ] || S=.
python3 -B /app/output/rewind_isobars.py --skill-dir "$S" --input /input --work /app/rewind-work --output /app/rewind-output
```

[色彩与文字规范](references/front_style.md) · [拓扑、增补与排障](references/radar_returns.md) · [本地检验记录](SUBMISSION.md) · [许可](LICENSE.txt)
