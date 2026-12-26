# 复核路线

在本包根目录运行完整自测。测试使用合成数据，安装步骤见 [README](README.md)。

```sh
python3 -B -m unittest discover -s tests -v
```

随后执行 `python3 -B examples/minimal-demo/run_demo.py`。演示在两个临时目录分别跑普通和严格合同，调用分析、独立复算与交付核验。终端应出现两次 `completed`。过程会检查原件字节、公开清单与两种分母，退出后清理。

## 从原表到结论

| 核查处 | 通过条件 | 可复查的证据 |
|---|---|---|
| 组列与读数 | `class` 识别为类别，空值和 `fault` 分开记账 | `hypothesis.json`、`raw_audit.inventory`、`ledgers` |
| 主分析分母 | 21 行中有 19 行有效，三组为 7、6、6 | `cohort`、`grouping` |
| 敏感性 | 同组 `8.6` 的两次记录只在去重分支合一，`65.0` 保留在主分析 | `duplicate_sensitivity` 中 19 对 18，`outliers.json` |
| 检验解释 | 核实组序、检验族、Holm 校正、效应方向和区间单位 | `estimates.full.contrasts`、`report.md` |
| 合同优先 | 严格模式中每键一行，四个键与数值都能对应 | `stats.json`、`check_report_trace` |
| 公开清单 | 只有统计文件和报告，工作回执完整 | `work/result.json`、`delivery_audit` |

## 反例与回归护栏

- `test_trace_direct_reject_extra_numbers` 检查补写数字、重复、漏键、改值和多余空行。`test_contract_forces_exact_report_even_if_task_requests_table` 验证格式优先级。
- `test_group_selection_holm_and_robustness` 修改效应量后必须被复算拦截。`test_utf16_route_ledgers_and_report` 检查中文列名、账本和被改动的正文。
- `test_hc3_reset_and_deleted_influence` 检查回归诊断。`test_zero_variance_no_fake_ci` 和 `test_collinearity_and_nonfinite` 要求退化样本给出明确原因。
- `test_prespecified_rank_sqlite_is_read_only`、`test_stdlib_fallback_and_wal` 核查原件保护、未合并日志及缺依赖路径。
- `test_authorizer_denies_writes_functions_and_multiple_statements` 验证数据库操作边界。`test_four_ledgers_retain_and_exact_drop` 与 `test_modified_z_separate_from_tukey` 核验双分母和离群规则。
- `test_science_report_and_stats_drift` 与 `test_private_receipt_custom_names_and_strict_keys` 核验叙述、数值、定制文件名与回执分流。

复核自有案例时，按 [README](README.md) 保留独立工作目录，先查 `result.json` 的 `status` 与 `uncertainty`，再分别运行 `estimate_replay.py` 和 `flight_io.py`。前者复算统计量并检查正文，后者核对输入输出指纹和合同完整性。两项均通过后，仍需结合采样方案判断观测独立性、缺失机制和方法是否适合。
