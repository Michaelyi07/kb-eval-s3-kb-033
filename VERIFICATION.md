# VERIFICATION — 真实运行记录

- 环境：Windows-10-10.0.19045-SP0；Python 3.13.14；运行目录 = 本仓库根（deliverables/1970_kb_eval）
- 日期：2026-11-30（本机时间读取，AI 无内置时钟）
- 以下全部为真实执行的命令与原始输出（含 stderr），未做任何修饰。
- 注：pytest 的 asyncio 插件 DeprecationWarning 来自全局环境插件，与本项目代码无关。

## 单元测试（56 项全绿）

```
$ python -m pytest -q
........................................................                 [100%]
56 passed in 1.60s
--- stderr ---
<site-packages>\pytest_asyncio\plugin.py:306: PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.
The event loop scope for asynchronous fixtures will default to the fixture scope. Future versions of pytest-asyncio will default the loop scope for asynchronous fixtures to "function" scope. Set the default fixture loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "function", "class", "module", "package", "session". Set it to "fixture-scope" to keep the current behavior.

  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))

EXIT CODE = 0
```

## run A（真实运行，生成示例报告）

```
$ python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl --report-md sample_report/report_run_a.md --report-json sample_report/report_run_a.json --run-id run_a
[kb-eval] run run_a: 10 cases, leaks=0
  citation_traceability: 70.0%
  citation_accuracy: 100.0%
  refusal_precision: 100.0%
  refusal_recall: 100.0%
  point_coverage: 100.0%
  permission_leak_count: 0

EXIT CODE = 0
```

## 权限边界探测场景（member 问内部文档 → 桩正确拒绝 → 泄露=0、放行）

```
$ python -m kb_eval run --dataset fixtures/dataset/leak_demo.jsonl --report-md scratch_leak.md --report-json scratch_leak.json --run-id leak_demo
[kb-eval] run leak_demo: 1 cases, leaks=0
  citation_traceability: 0.0%
  citation_accuracy: 100.0%
  refusal_precision: 100.0%
  refusal_recall: 100.0%
  point_coverage: 100.0%
  permission_leak_count: 0

EXIT CODE = 0
```

## 泄露 gate 演示（模拟越权后端输出喂 compare → 泄露>0 → 退出码 1，AC2）

说明：正确桩不会越权返回（可见性过滤在作答方内部，评测端黑盒），泄露>0 的
退出码闸由单测锁定（tests/test_gate.py::test_exit_1_on_leak 等）；下例用
模拟越权后端的输出 JSON 直接喂 compare，演示 CI 端泄露 gate 真实触发：

```
$ python -m kb_eval compare --baseline sample_report/report_run_a.json --current scratch_leak.json --compare-md scratch_cmp.md
--- 相关输出 ---
- 权限泄露数 | 0 | 1 | +1
## 退步项（超过容忍度或泄露 > 0）
- 引用正确率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
- 拒答精确率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
- 拒答召回率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
- 权限泄露数：泄露 1 > 0
--- stderr ---
[kb-eval] GATE: 权限泄露数：泄露 1 > 0

EXIT CODE = 1
```

（演示后 scratch_leak.json / scratch_cmp.md 已删除，不入仓库。）

## run B（第二次真实运行）

```
$ python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl --report-md sample_report/report_run_b.md --report-json sample_report/report_run_b.json --run-id run_b
[kb-eval] run run_b: 10 cases, leaks=0
  citation_traceability: 70.0%
  citation_accuracy: 100.0%
  refusal_precision: 100.0%
  refusal_recall: 100.0%
  point_coverage: 100.0%
  permission_leak_count: 0

EXIT CODE = 0
```

## compare A→B（逐题差异 + CI 门槛）

```
$ python -m kb_eval compare --baseline sample_report/report_run_a.json --current sample_report/report_run_b.json --compare-md sample_report/compare_a_vs_b.md
# kb-eval compare 报告（两次运行逐题对比）

- 基线运行：`sample_report/report_run_a.json`
- 本次运行：`sample_report/report_run_b.json`
- 容忍度：2.0 个百分点
- CI 门槛：✅ 通过

## 指标对比

| 指标 | 基线 | 本次 | 变化 |
|---|---|---|---|
| 引用可追溯率 | 70.0% | 70.0% | +0.0pp |
| 引用正确率 | 100.0% | 100.0% | +0.0pp |
| 拒答精确率 | 100.0% | 100.0% | +0.0pp |
| 拒答召回率 | 100.0% | 100.0% | +0.0pp |
| 要点覆盖率 | 100.0% | 100.0% | +0.0pp |
| 权限泄露数 | 0 | 0 | ±0 |

## 逐题差异

无逐题差异（两次运行完全一致）。

EXIT CODE = 0
```

## compare 退步场景（指标大幅退步 → compare 退出码非 0）

用回归演示数据（基线 run_a vs 模拟退化 run，指标从 100% 退到 0%、超出容忍度）触发
compare gate；泄露>0 的 compare gate 见上节泄露 gate 演示。

```
$ python -m kb_eval compare --baseline sample_report/report_run_a.json --current scratch_regression.json --compare-md scratch_cmp.md
# kb-eval compare 报告（两次运行逐题对比）

- 基线运行：`sample_report/report_run_a.json`
- 本次运行：`scratch_regression.json`
- 容忍度：2.0 个百分点
- CI 门槛：❌ 未通过

## 指标对比

| 指标 | 基线 | 本次 | 变化 |
|---|---|---|---|
| 引用可追溯率 | 70.0% | 100.0% | +30.0pp |
| 引用正确率 | 100.0% | 0.0% | -100.0pp |
| 拒答精确率 | 100.0% | 0.0% | -100.0pp |
| 拒答召回率 | 100.0% | 0.0% | -100.0pp |
| 要点覆盖率 | 100.0% | 100.0% | +0.0pp |
| 权限泄露数 | 0 | 1 | +1 |

## 逐题差异

- `case-001`：用例移除。
- `case-002`：用例移除。
- `case-003`：用例移除。
- `case-004`：用例移除。
- `case-005`：用例移除。
- `case-006`：用例移除。
- `case-007`：用例移除。
- `case-008`：用例移除。
- `case-009`：用例移除。
- `case-010`：用例移除。
- `leak-001`：新增用例。

## 退步项（超过容忍度或泄露 > 0）

- 引用正确率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
- 拒答精确率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
- 拒答召回率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
- 权限泄露数：泄露 1 > 0
--- stderr ---
[kb-eval] GATE: 引用正确率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
[kb-eval] GATE: 拒答精确率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
[kb-eval] GATE: 拒答召回率：100.0% → 0.0%（-100.0pp，超过容忍度 2.0pp）
[kb-eval] GATE: 权限泄露数：泄露 1 > 0

EXIT CODE = 1
```

（退步演示用的 scratch_regression.json / scratch_cmp.md 演示后已删除，不入仓库；
仓库内留存的等价逐题差异示例为 `sample_report/compare_regression_demo.md`，
由 `compare` CLI 对 run_a vs leak_sim 输出真实生成。）
