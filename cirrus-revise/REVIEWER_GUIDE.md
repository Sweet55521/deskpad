# 评审复核路线

从包根复跑。所有样稿和图片均动态生成，正式示例使用系统临时目录。先在终端观察失败原因，再查产物，避免将某个命令运行结束等同于完成验收。

```sh
python3 -B -m unittest discover -s tests -v
python3 -B examples/minimal-demo/run_demo.py
```

## 先看可独立验证的结果

1. 检查示例目录的 case.json 与 revision_plan.json。合同只允许 presentation.pptx。示例应报告 completed，原第 1 页去了第 2 页，第 2 页删除，第 3 页成为首页。程序重开成稿并核对图值、标题和独立验收返回的 SHA-256。
2. 阅读 scripts/part_witness.py 的 sequence、verify_template、verify_untouched_slides_sha256 和 proof。模板件按解压后的原始字节锁定，关系文件也包括在内。检查 test_template_and_slide_relationships_frozen 如何向关系文件附加一个空格并确认失败。
3. 查看 scripts/slide_suture.py 的 operate、replace_picture、sync_chart_and_workbook、reindex、prune 和 refine_pages。分别跟踪原图复用、跨 Run 改字、图值双写、删页后可达性及改坏回退。
4. 核对 scripts/flight_io.py 的 publish_guard 与 review_root。前者将受限副产物分流，后者用交付物和工作区记录重建只读核验视图。对照 test_auto_restricted_artifacts_and_saved_validation。
5. 有实际委托稿时按 README 的三步命令另行执行。检查 content_map.json 内 base_sha、deck_sha、old_to_new、pages、outcome 和 adjustments，并比对 versions/ 的两个端点。相同摘要只存一份。独立新建没有源稿，base_sha 为空，只保存成稿版本。

6. 在 tests/test_delivery.py 复查纯 PDF 新建、模板媒体清理、末尾追加和公开契约。确认真实导出测试没有跳过，缺导出器时不得伪造 PDF 路径。对照 tests/test_evidence.py 检查指标、正负号、单位与改写分流。

## 核心护栏清单

- [ ] 未改页与对应 .rels、母版、版式和主题字节一致。复核时使用原页号，即使 slide 文件名和播放顺序不同。
- [ ] 保留动态页码、超链接、Run 格式和静态文字边界。原文匹配有歧义或跨域时中止。
- [ ] 裁切图重新居中，其他页面引用的旧图片仍存在。图表缓存和工作表目标格分别回读并与指令比对。
- [ ] 删除页、独占备注与资源的内部关系和类型声明已清理。指向删除页的保留链接使改稿中止。
- [ ] 调整候选出现相同或更多缺陷时恢复原修改页字节。测试中的模拟计数用于验证分支，实际导出能力以 preview.mode 为准。
- [ ] 页序和白名单均符合合同。失败查看 uncertainty、missing_files、missing_fields 和 restored，禁止拿上一版文件作为本次通过依据。

## 视觉复核

preview.mode 为 PDF+pixels 才有实际页面像素记录。PDF 表示已导出且缺像素检查，xml-only 表示没有完成渲染。从 overview.png 逐页定位，再打开实际导出的 PDF 核实字体替代、图例遮挡、负号和脚注，试点链接并在图表的数据编辑窗核对数值。自动检测提供越界和重叠线索，讲稿逻辑与学术准确性仍需人工判断。
