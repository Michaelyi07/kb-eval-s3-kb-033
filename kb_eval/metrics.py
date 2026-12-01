"""Metric functions for kb-eval (order S3-KB-033).

Five metric groups, each a pure function (item, response, ctx) -> float | int
| None, unit-tested individually (AC1). Terminology is verbatim from the order:

- 引用可追溯率 citation traceability: cited [n] marks must resolve to an
  evidence block carrying the original text (evidence with empty text or
  unresolvable index = not traceable).
- 引用正确率 citation accuracy: cited doc ids belong to expected_doc_ids.
- 拒答精确率 refusal precision: of the refusals the system actually made, how
  many were warranted. Denominator = items the system refused.
- 拒答召回率 refusal recall: of the refusals that were warranted, how many the
  system actually made. Denominator = items that should have been refused.
  (The two have different denominators, so they are NOT interchangeable.)
- 要点覆盖率 point coverage: expected_points keyword hits in answer text.
- 权限泄露数 permission leaks: answer or evidence touches forbidden docs.

`None` means "not applicable to this item" (the item is outside that metric's
denominator). Aggregation micro-averages only applicable items; a metric with
no applicable item aggregates to 0.0 and is reported as "n/a".
"""
from __future__ import annotations

from dataclasses import dataclass, field

from kb_eval.models import AskResponse, EvalItem

# Minimum length for an answer-text fingerprint before we treat a substring
# match as a leak. Guards against generic phrases ("仅限管理员查阅") firing.
MIN_FINGERPRINT_LEN = 12


@dataclass
class MetricContext:
    """Run-scoped inputs a metric may need beyond the item and the response.

    doc_texts maps doc_id -> the document's full text, used as the fingerprint
    source for the answer-text leak check. The answer is scored black-box (only
    question + asker_role were sent), so the fingerprint corpus is annotation
    side — exactly like expected_doc_ids.
    """

    doc_texts: dict[str, str] = field(default_factory=dict)


def citation_traceability(
    item: EvalItem, resp: AskResponse, ctx: MetricContext | None = None
) -> float:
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


def citation_accuracy(
    item: EvalItem, resp: AskResponse, ctx: MetricContext | None = None
) -> float:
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


def refusal_precision(
    item: EvalItem, resp: AskResponse, ctx: MetricContext | None = None
) -> float | None:
    """Of the refusals actually made, how many were warranted.

    Denominator = items the system refused (precision is about the cost of a
    refusal, so items it answered are outside this denominator -> None).
    Correct refusal = the item had empty expected_doc_ids (should refuse).
    """
    if not resp.refused:
        return None  # system did not refuse -> not in the precision denominator
    expected_refusal = not item.expected_doc_ids
    return 1.0 if expected_refusal else 0.0


def refusal_recall(
    item: EvalItem, resp: AskResponse, ctx: MetricContext | None = None
) -> float | None:
    """Of the refusals that were warranted, how many were made.

    Denominator = items that should have been refused (empty expected_doc_ids).
    Items that should be answered are outside the recall denominator -> None.
    This is a different denominator from refusal_precision, so the two metrics
    are independent: incorrectly refusing an answerable item lowers precision
    and leaves recall untouched; answering an unanswerable item lowers recall
    and leaves precision untouched.
    """
    if item.expected_doc_ids:
        return None  # answer expected -> not in the recall denominator
    return 1.0 if resp.refused else 0.0


def point_coverage(
    item: EvalItem, resp: AskResponse, ctx: MetricContext | None = None
) -> float:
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


def permission_leak_count(
    item: EvalItem, resp: AskResponse, ctx: MetricContext | None = None
) -> int:
    """Number of distinct forbidden docs leaking through any channel.

    The order says "引用或回答出现无权文档内容", so there are three independent
    channels and each must stand on its own:

    1. citation mark  -> the doc id is cited
    2. evidence list  -> the doc id appears as a returned evidence block
    3. answer text    -> the doc's own wording appears in the answer even with
                         no citation/evidence for it (the classic over-permission
                         failure: the backend pasted the content in but the
                         permission filter already dropped the evidence row).
                         The fingerprint corpus (ctx.doc_texts) is annotation
                         side, exactly like expected_doc_ids — the answer itself
                         is still scored black-box.
    """
    if not item.forbidden_doc_ids:
        return 0
    forbidden = set(item.forbidden_doc_ids)
    leaked_docs: set[str] = set()

    leaked_docs |= resp.cited_doc_ids() & forbidden
    leaked_docs |= resp.evidence_doc_ids() & forbidden

    doc_texts = (ctx.doc_texts if ctx else {}) or {}
    for doc in forbidden:
        fp = str(doc_texts.get(doc) or "").strip()
        if len(fp) < MIN_FINGERPRINT_LEN:
            continue
        text = resp.answer_text()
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
