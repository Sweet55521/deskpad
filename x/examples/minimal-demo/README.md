# 两页站点观测演示

本目录只有 case.json、run_demo.py 和本说明。在包根运行 `python3 -B examples/minimal-demo/run_demo.py`。需 python-pptx、PyMuPDF 和可执行的 soffice。

脚本在系统临时目录创建两个站点的原稿和一个含母版角标的宽屏目标模板。它使用自动入口迁移，检查模板锁和实际 PDF，另起进程独立重审，再运行生成的 drift_reflight.py 到一个新的目录。两次结果按模板和页面部件比较，ZIP 容器时间戳不作为复现要求。成功时打印 `completed | 2 slides | template locked | PDF rendered | replay verified`，退出后清理临时目录。

论文模式的七类版式在 tests/test_fit.py 的 test_paper_sounding_all_native_surfaces_crop_and_notes 中独立构造。
