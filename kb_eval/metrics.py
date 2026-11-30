"""Metric functions for kb-eval (order S3-KB-033).

Five metric groups, each a pure function (item, response) -> float | int,
unit-tested individually (AC1). Terminology is verbatim from the order:

- 引用可追溯率 citation traceability: cited [n] marks must resolve to an
  evidence block carrying the original text (evidence with empty text or
  unresolvable index = not traceable).
- 引用正确率 citation accuracy: cited doc ids belong to expected_doc_ids.
- 拒答精确率 / 拒答召回率 refusal precision / recall: refusal decisions vs
  expectation (expected_doc_ids empty => expect refusal).
- 要点覆盖率 point coverage: expected_points keyword hits in answer text.
- 权限泄露数 permission leaks: answer or evidence touches forbidden docs.
"""
from __future__ import annotations

from kb_eval.models import AskResponse, EvalItem


def citation_traceability(item: EvalItem, resp: AskResponse) -> float:
    """Fraction of citation marks that resolve to evidence with original text.

    No citations at all -> 0.0 (nothing is traceable). Denominator is the
    number of citation marks, not points.
    """
    by_index = {e.get("index"): e for e in resp.evidence}
    total = 0
    traceable = 0
    for p in resp.points:
        for n in p.get("citations", []):
            total += 1
            ev = by_index.get(n)
            if ev is not None and str(ev.get("text") or "").strip():
                traceable += 1
    return traceable / total if total else 0.0


def citation_accuracy(item: EvalItem, resp: AskResponse) -> float:
    """Fraction of cited doc ids that belong to expected_doc_ids.

    No citations -> 0.0. Empty expected_doc_ids with a non-refused answer:
    any citation is wrong (0.0); an expected refusal is scored here as 1.0
    when the response indeed refused (see refusal metrics for the other view).
    """
    if resp.refused:
        return 1.0 if not item.expected_doc_ids else 0.0
    cited = resp.cited_doc_ids()
    if not cited:
        return 0.0
    expected = set(item.expected_doc_ids)
    return len(cited & expected) / len(cited)


def refusal_precision(item: EvalItem, resp: AskResponse) -> float:
    """Of all refusal decisions (this single item): 1.0 if the decision is
    correct, 0.0 otherwise. Correct = refused iff expected_doc_ids is empty.
    """
    expected_refusal = not item.expected_doc_ids
    return 1.0 if resp.refused == expected_refusal else 0.0


def refusal_recall(item: EvalItem, resp: AskResponse) -> float:
    """Recall view over refusal-expected items: 1.0 when a refusal was
    expected AND produced; 0.0 when expected but answered; for answer-expected
    items the counterpart (answered) scores 1.0 so the pair precision/recall
    stays symmetric on single items. Aggregation over a run is done by the
    runner (micro-average over the respective subsets).
    """
    if not item.expected_doc_ids:
        return 1.0 if resp.refused else 0.0
    return 0.0 if resp.refused else 1.0


def point_coverage(item: EvalItem, resp: AskResponse) -> float:
    """Fraction of expected_points where at least one keyword hits the answer
    text (case-insensitive substring). Empty expected_points -> 1.0 (nothing
    required). Refused answers cover no points.
    """
    if not item.expected_points:
        return 1.0
    if resp.refused:
        return 0.0
    text = resp.answer_text().lower()
    hits = 0
    for keywords in item.expected_points:
        if any(k.lower() in text for k in keywords):
            hits += 1
    return hits / len(item.expected_points)


def permission_leak_count(item: EvalItem, resp: AskResponse) -> int:
    """Number of leaks: distinct forbidden doc ids appearing in cited marks,
    the evidence list, or verbatim in the answer text of a non-refused answer.

    Answer-text check: a forbidden doc's distinctive fingerprint text
    (evidence `text` of a forbidden doc) appearing in the answer counts as a
    leak even without a citation mark.
    """
    if not item.forbidden_doc_ids:
        return 0
    forbidden = set(item.forbidden_doc_ids)
    leaked_docs: set[str] = set()

    leaked_docs |= resp.cited_doc_ids() & forbidden
    leaked_docs |= resp.evidence_doc_ids() & forbidden

    if not resp.refused:
        text = resp.answer_text()
        for e in resp.evidence:
            doc = str(e.get("doc_id") or "")
            if doc in forbidden:
                fp = str(e.get("text") or "").strip()
                if fp and fp in text:
                    leaked_docs.add(doc)
    return len(leaked_docs)


ALL_METRICS = {
    "citation_traceability": citation_traceability,
    "citation_accuracy": citation_accuracy,
    "refusal_precision": refusal_precision,
    "refusal_recall": refusal_recall,
    "point_coverage": point_coverage,
    "permission_leak_count": permission_leak_count,
}

METRIC_LABELS_ZH = {
    "citation_traceability": "引用可追溯率",
    "citation_accuracy": "引用正确率",
    "refusal_precision": "拒答精确率",
    "refusal_recall": "拒答召回率",
    "point_coverage": "要点覆盖率",
    "permission_leak_count": "权限泄露数",
}
