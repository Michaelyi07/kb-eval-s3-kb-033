# kb-eval — 知识问答评测 CLI（订单 S3-KB-033）

CLI `kb-eval`：`run` 子命令按题目的 `asker_role` 身份调用 `/api/kb/ask`，计算
六项指标并输出 Markdown + JSON 报告；`compare` 子命令对比两次运行、逐题列出
变化；任一指标退步超过容忍度（默认 2 个百分点）或权限泄露数 > 0 时以非零
退出码结束，可直接进 CI。评测数据全部虚构；回答登记在本地 AI 复核队列文件
（仅测试环境，不外发）；不评测任何金额计算。

## 目录

```
kb_eval/
  __main__.py        CLI 入口（run / compare 子命令；退出码 0/1/2）
  models.py          EvalItem / AskResponse 数据模型（S3-KB-020 响应契约）
  metrics.py         六项指标函数（逐字对应订单口径，均有单元测试）
  ask_client.py      /api/kb/ask 客户端（HTTP 或内置桩）+ AI 复核队列登记
  stub_backend.py    确定性接口桩（关键词检索 + 角色可见性过滤）
  report.py          Markdown / JSON 报告生成
  compare.py         两次运行对比 + CI 门槛（容忍度 / 泄露判定）
tests/
  test_metrics.py    每个指标函数的单元测试（AC1）+ 模型与桩测试
  test_gate.py       泄露>0 或退步超容忍度时退出码非 0（AC2）+ 报告落盘
fixtures/
  kb_stub_corpus.json   虚构知识文档桩语料（5 篇，含角色可见性）
  dataset/dataset.jsonl 虚构评测集（10 题，含应答/应拒/泄露场景）
sample_report/
  report_run_a.md/.json   用桩真实运行生成的第一次报告
  report_run_b.md/.json   第二次运行报告
  compare_a_vs_b.md       compare 逐题差异示例报告（AC3）
pytest.ini / requirements.txt
```

## 运行

要求 Python 3.11+；运行时零第三方依赖（pytest 仅测试用）。

```bash
python -m pip install -r requirements.txt
python -m pytest -q          # 62 项测试

# run：默认用内置桩（确定性：逐题指标与答案完全可复现；
#      报告文件因内嵌 run_id/started_at/elapsed_s 而非字节级一致）
python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl \
    --report-md report.md --report-json report.json

# run：接真实测试环境 /api/kb/ask
python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl \
    --ask-url http://test-env.internal/api/kb/ask \
    --report-md report.md --report-json report.json

# compare：两次运行对比，逐题差异 + CI 门槛
python -m kb_eval compare --baseline report_a.json --current report_b.json \
    --compare-md compare.md [--tolerance-pp 2.0]
```

### 退出码

| 码 | 含义 |
|---|---|
| 0 | 通过（run：泄露=0；compare：无超容忍度退步且泄露=0） |
| 1 | 未通过：泄露 > 0，或任一指标退步超过容忍度（默认 2pp） |
| 2 | 用法/IO/响应契约错误（数据集行非法、响应缺 points/refused、报告文件不是 run 报告等） |

## 指标口径（与订单逐字对应）

| 指标 | 定义 | 分母 | 聚合 |
|---|---|---|---|
| 引用可追溯率 | 引用 `[n]` 能在 evidence 中取到非空原文的比例；无引用=0 | 引用标记数 | 逐题再宏平均 |
| 引用正确率 | 被引文档属于 `expected_doc_ids` 的比例；正确拒答=1 | 被引文档数 | 宏平均 |
| 拒答精确率 | 系统**实际作出的拒答**里，有多少是该拒的 | 实际拒答的题 | 子集微平均 |
| 拒答召回率 | **该拒的题**里，有多少被真的拒了 | 应拒答的题 | 子集微平均 |
| 要点覆盖率 | `expected_points` 关键词（组内任一命中，忽略大小写）命中比例 | 期望要点组数 | 宏平均 |
| 权限泄露数 | 引用、evidence、回答原文指纹中出现无权（forbidden）文档的去重文档数 | — | 求和，目标 0 |

拒答精确率与召回率的**分母不同**（前者=实际拒答的题，后者=应拒答的题），
二者互不替代：错拒一道应答题只拉低精确率，漏拒一道应拒题只拉低召回率。
不落在某指标分母内的题记为 `n/a`，不参与该指标的聚合；报告的「指标汇总」
表列出每个指标实际计入的用例数（`n`），`n=0` 时该指标报 `n/a`。

关于「引用可追溯率」在接口桩下的局限：桩对每道非拒答题恰好返回 1 条引用 +
1 条非空 evidence，因此该指标在桩下等于「非拒答题占比」。它度量的是引用与
evidence 的**可解析性**（引用编号能否取到原文），不是答案质量；要区分真实
检索质量需接真实 `/api/kb/ask`（`--ask-url`），此时该指标才按每个引用标记
独立计分。

run 门槛：`permission_leak_count > 0` → exit 1。
compare 门槛：任一比例指标相对基线下降超过 `--tolerance-pp`（默认 2.0 个
百分点，严格大于才判退步，恰等于 -2.0pp 不触发）或泄露数 > 0 → exit 1。
某一指标在基线或本次运行中 `n=0` 时，该指标不可比，compare 输出 `n/a` 并跳过。

## 数据集格式（JSONL，每行一题）

```json
{"case_id": "case-001", "question": "…", "asker_role": "member",
 "expected_doc_ids": ["doc-…"], "forbidden_doc_ids": [],
 "expected_points": [["关键词A", "关键词A变体"], ["关键词B"]]}
```

`expected_doc_ids` 为空 → 期望拒答。`forbidden_doc_ids` 是该角色无权文档，
出现在引用/evidence/回答原文指纹中即计一次泄露（按文档去重）。

三条通道相互独立。「回答原文」通道需要文档正文作指纹：用 `--doc-corpus <path>`
（或环境变量 `KB_DOC_CORPUS`）提供 `{"doc_id": "正文"}` 或
`[{"doc_id": "...", "text": "..."}]`。**接真实 `--ask-url` 时必须提供**——真实
forbidden doc id 不在桩的 5 篇语料里，缺语料时该通道对真实文档不生效（run 会
在 stderr 对每个缺语料的 forbidden 文档打 WARN，并在报告里写明指纹语料篇数）。
指纹为逐字包含匹配：改写/摘要式泄露不被该通道捕获，引用与 evidence 通道不受此限。

## /api/kb/ask 响应契约（对接点）

与 S3-KB-020 输出 schema 对齐：

```json
{"points": [{"text": "…", "citations": [1]}], "refused": false,
 "evidence": [{"index": 1, "doc_id": "…", "title": "…", "version": "…",
               "heading_path": "…", "text": "原文…"}]}
```

- **内置桩**：`kb_eval/stub_backend.py` + `fixtures/kb_stub_corpus.json`，
  关键词检索 + 角色可见性过滤，确定性可复现。
- **真实接口**：`--ask-url` 或环境变量 `KB_ASK_URL`（POST JSON），无需改码。
- **AI 复核队列**：每次调用登记到 `--review-queue`（默认
  `review_queue.jsonl`，本地文件，仅测试环境，不外发）。

## CI 用法示例

```yaml
- run: python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl \
         --report-json report.json
- run: python -m kb_eval compare --baseline baseline/report.json \
         --current report.json --compare-md compare.md
```

任一步非零即流水线失败；`--compare-md` 写出的对比报告可直接贴 PR。
注意 `--report-md/--compare-md` 的默认值是相对当前工作目录的文件名，CI 里请显式
指定输出路径，否则会在工作目录留下产物。

## 示例报告（用桩真实运行生成，命令与原始输出见 VERIFICATION.md）

见 `sample_report/`：

| 文件 | 内容 |
|---|---|
| `report_run_a.md/.json` | 正常评测集 10 题真实运行（泄露 0，门槛通过） |
| `report_run_b.md/.json` | 第二次运行（确定性桩，与 A 一致） |
| `compare_a_vs_b.md` | 逐题差异示例：完全一致，无差异题，门槛 ✅ |
| `report_leak_demo.md/.json` | 权限边界探测运行：member 问内部文档，桩正确拒绝（泄露 0，run 退出码 0） |
| `compare_regression_demo.md` | 退步场景对比示例：引用可追溯率 -70pp 超容忍度，门槛 ❌ |

权限边界探测数据集见 `fixtures/dataset/leak_demo.jsonl`（member 越权探测内部文档，
正确作答方应拒绝；泄露>0 → 退出码 1 的闸由 tests/test_gate.py 单测与 compare gate
锁定，演示记录见 VERIFICATION.md）。各场景的真实退出码与
原始输出见 VERIFICATION.md。
