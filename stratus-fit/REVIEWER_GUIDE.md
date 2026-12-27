# 从原件到投影的核查路线

本机执行时先把 S 改为包根绝对路径。单测使用临时目录内的自建资料，实投单测用同一册合并三种背景，初次导出与试调共启动两次 LibreOffice。独立演示另执行两次编排和一次复核。

```sh
S=/skills/weekly-skill
python3 -B "$S/examples/minimal-demo/run_demo.py"
python3 -B -m unittest discover -s "$S/tests" -v
```

## 原稿与模板

- 打开 test_ice_core_locks_media_and_chart_and_crosswind_targets_slot。核对冻结页的图片、图表、工作簿与新稿指纹，再检查只改变图表 XML 末尾一个换行后能否拒收。
- test_template_relationship_bytes_after_migration 在模板关系中加入无关空白，迁移前后按原始字节逐项对比。若强制模板锁与零自动缩放冲突，脚本应报告未决事项。
- test_placeholder_partial_inheritance_ghost_and_field 让偏移量来自页面、尺寸来自版式，同时放入空提示框和动态页码，检查保留范围。
- test_group_world_coordinates_and_cell_level_contrast 将透明双列表格放在两种底色上。逐格复查，避免中心取色让相邻两格误用同一前景。
- test_clean_fonts_and_bounded_render_trials_restore_bytes 用替代的渲染缺陷序列检查干净页、持平、变差、出错和改善。比较的是完整 PPTX 的原始字节。

## 论文及二次验真

- test_paper_sounding_all_native_surfaces_crop_and_notes 创建论文并覆盖七种版式。核对可编辑卡片、流程箭头、真图 DPI、浅色托盘和三线表，再修改备注验证出处检查。
- test_unbound_paper_numbers_units_figure_and_duplicate_card 分别注入读数、单位、图号、摘录和同句复读错误，须逐条拦截。
- test_projection_count_and_missing_visible_phrase 在真实 PDF 中验证错误页数与文字缺失。自动化检查不能判断论文论据是否足够，应另审图注归属、限定条件和图表单位。
- test_evidence_bundle_and_allowlist_diversion 比较默认输出与只允许一份 PPTX 的合同，核查回执、报告和复跑器是否准确分流。


## 像素复核与回放

- test_projection.py 用内存 PDF 验证低对比表元、静态装饰边界、交叠、越界和未动页退化回滚。真实合并用例核查渐变亮带上的文字得到修复，图片与图案背景页的像素保持一致。
- test_flight_context.py 在三个新目录分别重放缺省输入、旧稿与带原生工作簿的论文稿，直接比对成稿字节。
- test_migration.py 与 test_atmosphere.py 覆盖原生占位符、少行表、动态页码、主题引用、版式覆写、本地图件和跨格式素材摘要。
