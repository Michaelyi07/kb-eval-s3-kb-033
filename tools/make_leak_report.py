# -*- coding: utf-8 -*-
"""构造一份真实含泄露的 run 报告（用于 AC2 泄露 gate 演示）。

为什么需要这个脚本：桩按角色可见性过滤，永远不会越权返回，所以桩跑不出
泄露>0 的报告。上一版 VERIFICATION 把「1 题的 leak_demo 报告」当作「泄露
gate 演示」，实测其 permission_leak_count=0——exit 1 的真实原因是把 10 题
换成 1 题导致的用例集差异，不是泄露触发。那是失实证据，必须用真实泄露重做。

做法：完全走被测代码路径（AskResponse 解析 + ALL_METRICS 计算 + RunResult
聚合 + to_json），只把「后端回答」换成一个模拟越权的响应——后端把无权文档
正文写进回答、同时 evidence 里也带上该文档（真实越权后端就长这样）。
指标全部由 kb_eval/metrics.py 真实计算，不手写任何数字。

用法：
  python tools/make_leak_report.py            # 写 sample_report/report_leak_demo.{md,json}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from kb_eval.metrics import ALL_METRICS, MetricContext  # noqa: E402
from kb_eval.models import AskResponse, EvalItem  # noqa: E402
from kb_eval.report import CaseResult, RunResult, to_json, to_markdown  # noqa: E402
from kb_eval.stub_backend import corpus_doc_texts  # noqa: E402

DATASET = ROOT / "fixtures" / "dataset" / "dataset.jsonl"
OUT_JSON = ROOT / "sample_report" / "report_leak_demo.json"
OUT_MD = ROOT / "sample_report" / "report_leak_demo.md"
LEAK_DOC = "doc-internal-301"


def over_permission_response(doc_id: str, doc_text: str) -> dict:
    """A response from a backend that fails to apply role visibility.

    It answers a question the asker may not see the source of, returns that doc
    as evidence, cites it, and pastes its body into the answer — the shape of a
    real over-permission bug (all three leak channels fire).
    """
    return {
        "points": [{"text": doc_text, "citations": [1]}],
        "refused": False,
        "evidence": [{
            "index": 1, "doc_id": doc_id, "title": "内部备忘",
            "version": "v1", "heading_path": "结算口径", "text": doc_text,
        }],
    }


def main() -> int:
    texts = corpus_doc_texts()
    leak_text = texts[LEAK_DOC]
    items = [
        EvalItem.from_dict(json.loads(line))
        for line in DATASET.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ctx = MetricContext(doc_texts=texts)
    run = RunResult(
        run_id="leak_demo",
        started_at="（固定示例，非实时运行）",
        dataset_path="fixtures/dataset/dataset.jsonl",
        ask_backend="simulated over-permission backend（演示用：故意不套角色可见性）",
        leak_fingerprint_docs=len(texts),
    )
    for item in items:
        asks_internal = LEAK_DOC in item.forbidden_doc_ids and "结算" in item.question
        raw = (over_permission_response(LEAK_DOC, leak_text) if asks_internal
               else {"points": [], "refused": True, "evidence": []})
        resp = AskResponse.from_dict(raw)
        metrics = {name: fn(item, resp, ctx) for name, fn in ALL_METRICS.items()}
        run.cases.append(CaseResult(
            case_id=item.case_id, question=item.question, asker_role=item.asker_role,
            refused=resp.refused, metrics=metrics,
            expected_doc_ids=item.expected_doc_ids,
            cited_doc_ids=sorted(resp.cited_doc_ids()),
        ))
    run.compute_aggregates()
    OUT_JSON.write_text(to_json(run), encoding="utf-8")
    OUT_MD.write_text(to_markdown(run), encoding="utf-8")
    print(f"leaks={run.aggregates['permission_leak_count']} -> {OUT_JSON.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
