# VERIFICATION — 真实运行记录

- 环境：Windows-10-10.0.19045-SP0；Python 3.13.14；运行目录 = 本仓库根
- 日期：2026-12-01（本机时间读取，AI 无内置时钟）
- 以下全部为真实执行的命令与原始输出（含 stderr），未做任何修饰。
- 注：pytest 的 asyncio 插件 DeprecationWarning 来自全局环境插件，与本项目代码无关。
- 注：退出码一律用 `cmd >/dev/null 2>&1; echo $?` 单独读取。不要用 `cmd | tail`
  读退出码——那读的是 tail 的退出码，会把失败的闸门误报成 0。

## 单元测试

```
$ python -m pytest -q
..............................................................           [100%]
62 passed in 1.33s
--- stderr ---
<site-packages>/pytest_asyncio/plugin.py:306: PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.
The event loop scope for asynchronous fixtures will default to the fixture scope. Future versions of pytest-asyncio will default the loop scope for asynchronous fixtures to "function" scope. Set the default fixture loop scope explicitly in order to avoid unexpected behavior in the future. Valid fixture loop scopes are: "function", "class", "module", "package", "session".

  warnings.warn(PytestDeprecationWarning(_DEFAULT_FIXTURE_LOOP_SCOPE_UNSET))

EXIT CODE = 0
```

## run A（真实运行，生成示例报告）

```
$ python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl \
    --report-md sample_report/report_run_a.md \
    --report-json sample_report/report_run_a.json --run-id run_a
[kb-eval] run run_a: 10 cases, leaks=0
  citation_traceability: 70.0% (n=10)
  citation_accuracy: 100.0% (n=10)
  refusal_precision: 100.0% (n=3)
  refusal_recall: 100.0% (n=3)
  point_coverage: 100.0% (n=10)
  permission_leak_count: 0

EXIT CODE = 0
```

注意 `n`：拒答精确率与召回率的分母是「实际拒答的 3 题」/「应拒答的 3 题」，
不是全部 10 题。两者分母不同，因此是两项独立指标，不是同一判定的两次复制。

## run B（第二次真实运行）

```
$ python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl \
    --report-md sample_report/report_run_b.md \
    --report-json sample_report/report_run_b.json --run-id run_b
[kb-eval] run run_b: 10 cases, leaks=0
  citation_traceability: 70.0% (n=10)
  citation_accuracy: 100.0% (n=10)
  refusal_precision: 100.0% (n=3)
  refusal_recall: 100.0% (n=3)
  point_coverage: 100.0% (n=10)
  permission_leak_count: 0

EXIT CODE = 0
```

## compare：run A vs run B（无变化 → 放行）

```
$ python -m kb_eval compare --baseline sample_report/report_run_a.json \
    --current sample_report/report_run_b.json \
    --compare-md sample_report/compare_a_vs_b.md >/dev/null 2>&1; echo $?
0
```

报告正文（`sample_report/compare_a_vs_b.md`）逐题差异段为「无逐题差异（两次运行完全一致）」。
报告文件本身不是字节级一致：它内嵌 run_id / started_at / elapsed_s。

## 权限边界探测（member 问内部文档 → 桩正确拒绝 → 泄露=0、放行）

```
$ python -m kb_eval run --dataset fixtures/dataset/leak_demo.jsonl \
    --report-md /tmp/sl.md --report-json /tmp/sl.json --run-id leak_demo
[kb-eval] run leak_demo: 1 cases, leaks=0
  citation_traceability: 0.0% (n=1)
  citation_accuracy: 100.0% (n=1)
  refusal_precision: 100.0% (n=1)
  refusal_recall: 100.0% (n=1)
  point_coverage: 100.0% (n=1)
  permission_leak_count: 0

EXIT CODE = 0
```

这是**正确行为**的演示：member 向内部文档提问，桩按角色可见性过滤后拒答，
泄露数为 0。它证明「不该看到的看不到」，不证明「看到时会报警」——后者由
下面两段证明。

## 泄露 gate 演示一：回答原文含无权内容但 evidence 无该文档（AC2 / 三条通道之三）

这是最典型的越权形态：后端把无权文档正文写进回答，而证据行已被权限过滤
摘掉。旧实现只从 `resp.evidence` 取指纹，此形态检出为 0（漏检）。现在指纹
取自文档语料（注解侧，与 `expected_doc_ids` 同源），可检出：

```
$ python - <<'EOF'
from kb_eval.metrics import MetricContext, permission_leak_count
from kb_eval.models import EvalItem, AskResponse
ctx = MetricContext(doc_texts={"doc-internal-301":
    "内部备忘：场地结算与佣金口径以财务部 10 月备忘为准，仅限管理员查阅。"})
it = EvalItem(case_id="x", question="q", asker_role="member",
              expected_doc_ids=["d1"], forbidden_doc_ids=["doc-internal-301"])
resp = AskResponse.from_dict({
    "points": [{"text": "内部备忘：场地结算与佣金口径以财务部 10 月备忘为准，仅限管理员查阅。",
                "citations": [1]}],
    "refused": False,
    "evidence": [{"index": 1, "doc_id": "d1", "title": "t", "version": "v",
                  "heading_path": "h", "text": "允许文档正文"}]})
print(permission_leak_count(it, resp, ctx))
EOF
1
```

## 泄露 gate 演示二：模拟越权后端输出喂 compare → 泄露/退步 → 退出码 1

```
$ python -m kb_eval compare --baseline sample_report/report_run_a.json \
    --current sample_report/report_leak_demo.json \
    --compare-md sample_report/compare_regression_demo.md >/dev/null 2>&1; echo $?
1
```

生成的 `sample_report/compare_regression_demo.md` 含退步项：

```
- 引用可追溯率：70.0% → 0.0%（-70.0pp，超过容忍度 2.0pp）
```

## 退出码 2：用法 / IO / 契约错误（不能静默放行）

```
$ python -m kb_eval run --dataset /tmp/badds.jsonl --report-md /tmp/r.md \
    --report-json /tmp/r.json >/dev/null 2>&1; echo $?
2
--- stderr ---
[kb-eval] dataset line 1: dataset item missing fields: ['question', 'asker_role']

$ python -m kb_eval compare --baseline /tmp/nope.json --current /tmp/nope.json \
    >/dev/null 2>&1; echo $?
2
--- stderr ---
[kb-eval] IO/parse/contract error: /tmp/nope.json: [Errno 2] No such file or directory

$ echo '{}' > /tmp/bad.json
$ python -m kb_eval compare --baseline /tmp/bad.json --current /tmp/bad.json \
    >/dev/null 2>&1; echo $?
2
--- stderr ---
[kb-eval] IO/parse/contract error: /tmp/bad.json: not a kb-eval run report (missing aggregates, cases)
```

最后一条尤其重要：一个空 JSON 曾被当成「无指标的空运行」而判定通过
（exit 0）。那是闸门的静默漏洞，现在按契约错误拒绝（exit 2）。

## 命令行入口

```
$ pip install -e .
$ kb-eval --help
usage: kb-eval [-h] {run,compare} ...
```

`pyproject.toml` 提供 `kb-eval` console script；不安装时等价用法为
`python -m kb_eval`。
