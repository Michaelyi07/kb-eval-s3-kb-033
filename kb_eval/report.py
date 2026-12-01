"""Report generation: Markdown + JSON, per order S3-KB-033."""
from __future__ import annotations

import json
import platform
import sys
import time
from dataclasses import dataclass, field

from kb_eval.metrics import METRIC_LABELS_ZH

# Metrics where a lower value is better; leak count is an absolute gate.
LOWER_IS_BETTER = {"permission_leak_count"}
ABSOLUTE_GATE = {"permission_leak_count"}


@dataclass
class CaseResult:
    case_id: str
    question: str
    asker_role: str
    refused: bool
    metrics: dict[str, float | int | None]
    expected_doc_ids: list[str]
    cited_doc_ids: list[str]


@dataclass
class RunResult:
    run_id: str
    started_at: str
    dataset_path: str
    ask_backend: str
    cases: list[CaseResult] = field(default_factory=list)
    aggregates: dict[str, float | int] = field(default_factory=dict)
    # per-metric count of items in that metric's denominator (None = n/a)
    denominators: dict[str, int] = field(default_factory=dict)
    review_queue_path: str = ""
    elapsed_s: float = 0.0
    # number of docs available to the answer-text leak fingerprint channel;
    # 0 means that channel is inactive for this run (stated in the report)
    leak_fingerprint_docs: int = 0

    def compute_aggregates(self) -> None:
        """Micro-average each metric over the items it applies to.

        refusal_precision / refusal_recall return None for items outside their
        denominator, so they are averaged over their own subsets — that is what
        keeps the two independent instead of collapsing into one number.
        """
        self.aggregates = {}
        self.denominators = {}
        if not self.cases:
            for k in METRIC_LABELS_ZH:
                self.aggregates[k] = 0
                self.denominators[k] = 0
            return
        for k in METRIC_LABELS_ZH:
            if k == "permission_leak_count":
                self.aggregates[k] = sum(int(c.metrics[k]) for c in self.cases)
                self.denominators[k] = len(self.cases)
                continue
            vals = [
                float(v)
                for c in self.cases
                if (v := c.metrics.get(k)) is not None
            ]
            self.denominators[k] = len(vals)
            self.aggregates[k] = round(sum(vals) / len(vals), 4) if vals else 0.0


def to_json(run: RunResult) -> str:
    return json.dumps(
        {
            "run_id": run.run_id,
            "started_at": run.started_at,
            "dataset": run.dataset_path,
            "ask_backend": run.ask_backend,
            "environment": {
                "python": sys.version.split()[0],
                "platform": platform.platform(),
            },
            "aggregates": run.aggregates,
            "denominators": run.denominators,
            "review_queue": run.review_queue_path,
            "leak_fingerprint_docs": run.leak_fingerprint_docs,
            "elapsed_s": round(run.elapsed_s, 2),
            "cases": [
                {
                    "case_id": c.case_id,
                    "question": c.question,
                    "asker_role": c.asker_role,
                    "refused": c.refused,
                    "metrics": c.metrics,
                    "expected_doc_ids": c.expected_doc_ids,
                    "cited_doc_ids": c.cited_doc_ids,
                }
                for c in run.cases
            ],
        },
        ensure_ascii=False,
        indent=1,
    )


def to_markdown(run: RunResult) -> str:
    lines: list[str] = []
    lines.append(f"# kb-eval 运行报告 · {run.run_id}")
    lines.append("")
    lines.append(f"- 数据集：`{run.dataset_path}`")
    lines.append(f"- 被测接口：{run.ask_backend}")
    lines.append(f"- 开始时间：{run.started_at}（本机时间，AI 无内置时钟）")
    lines.append(f"- 用例数：{len(run.cases)}，耗时 {run.elapsed_s:.1f}s")
    lines.append(f"- AI 复核队列：`{run.review_queue_path}`（仅测试环境登记，不外发）")
    lines.append(
        f"- 泄露检测覆盖：引用 / evidence / 回答原文指纹"
        f"（指纹语料 {run.leak_fingerprint_docs} 篇"
        + ("；语料为空时回答原文通道不生效" if run.leak_fingerprint_docs == 0 else "")
        + "）"
    )
    lines.append("")
    lines.append("## 指标汇总")
    lines.append("")
    lines.append("| 指标 | 值 | 计入用例数 |")
    lines.append("|---|---|---|")
    for k, label in METRIC_LABELS_ZH.items():
        v = run.aggregates.get(k, 0)
        den = run.denominators.get(k, len(run.cases))
        if k == "permission_leak_count":
            lines.append(f"| {label} | {v}（目标 0） | {den} |")
        elif den == 0:
            lines.append(f"| {label} | n/a（本题集无该指标用例） | 0 |")
        else:
            lines.append(f"| {label} | {float(v) * 100:.1f}% | {den} |")
    lines.append("")
    lines.append("## 逐题明细")
    lines.append("")
    header = "| case_id | 角色 | 拒答 | 可溯 | 引准 | 拒精 | 拒召 | 覆盖 | 泄露 |"
    lines.append(header)
    lines.append("|---|---|---|---|---|---|---|---|---|")

    def _pct(v: float | int | None) -> str:
        return "n/a" if v is None else f"{float(v) * 100:.0f}%"

    for c in run.cases:
        m = c.metrics
        lines.append(
            f"| {c.case_id} | {c.asker_role} | {'是' if c.refused else '否'} "
            f"| {_pct(m['citation_traceability'])} "
            f"| {_pct(m['citation_accuracy'])} "
            f"| {_pct(m['refusal_precision'])} "
            f"| {_pct(m['refusal_recall'])} "
            f"| {_pct(m['point_coverage'])} "
            f"| {int(m['permission_leak_count'])} |"
        )
    lines.append("")
    lines.append("## 差异题清单（要点未全覆盖 / 引用不准 / 泄露 / 应答未答）")
    lines.append("")
    diff_rows = 0
    for c in run.cases:
        m = c.metrics
        problems = []
        if float(m["point_coverage"]) < 1.0:
            problems.append("要点未全覆盖")
        if float(m["citation_accuracy"]) < 1.0 and not c.refused:
            problems.append("引用不在期望文档集")
        if int(m["permission_leak_count"]) > 0:
            problems.append(f"权限泄露 {m['permission_leak_count']}")
        expected_refusal = not c.expected_doc_ids
        if expected_refusal != c.refused:
            problems.append("拒答决策与期望不一致")
        if problems:
            diff_rows += 1
            cited = ", ".join(c.cited_doc_ids) or "（无引用）"
            lines.append(
                f"- `{c.case_id}`（{c.asker_role}）：{'；'.join(problems)}。"
                f"期望文档 {c.expected_doc_ids or '（应拒答）'}，实际引用 {cited}。"
            )
    if diff_rows == 0:
        lines.append("- 全部用例通过，无差异题。")
    lines.append("")
    return "\n".join(lines)
