"""Unit tests for every metric function (AC1) + models + stub backend."""
from __future__ import annotations

import pytest

from kb_eval.metrics import (
    MetricContext,
    citation_accuracy,
    citation_traceability,
    permission_leak_count,
    point_coverage,
    refusal_precision,
    refusal_recall,
)
from kb_eval.models import AskResponse, EvalItem


def item(**kw) -> EvalItem:
    base = dict(case_id="t", question="q", asker_role="member")
    base.update(kw)
    return EvalItem(**base)


def resp(points, evidence, refused=False) -> AskResponse:
    return AskResponse.from_dict(
        {"points": points, "refused": refused, "evidence": evidence}
    )


EV_OK = [
    {"index": 1, "doc_id": "d1", "title": "t1", "version": "v1",
     "heading_path": "h", "text": "材料需要营业执照"},
    {"index": 2, "doc_id": "d2", "title": "t2", "version": "v1",
     "heading_path": "h", "text": "会议室 8 小时"},
]


# ---------- citation_traceability ----------

class TestCitationTraceability:
    def test_all_citations_resolve_to_text(self):
        r = resp([{"text": "a", "citations": [1, 2]}], EV_OK)
        assert citation_traceability(item(), r) == 1.0

    def test_unresolvable_index_counts_against(self):
        r = resp([{"text": "a", "citations": [1, 9]}], EV_OK)
        assert citation_traceability(item(), r) == 0.5

    def test_empty_evidence_text_not_traceable(self):
        ev = [dict(EV_OK[0])]
        ev[0] = {**ev[0], "text": ""}
        r = resp([{"text": "a", "citations": [1]}], ev)
        assert citation_traceability(item(), r) == 0.0

    def test_no_citations_zero(self):
        r = resp([{"text": "a", "citations": []}], EV_OK)
        assert citation_traceability(item(), r) == 0.0

    def test_refused_answer_zero(self):
        r = resp([], [], refused=True)
        assert citation_traceability(item(), r) == 0.0


# ---------- citation_accuracy ----------

class TestCitationAccuracy:
    def test_cited_in_expected(self):
        it = item(expected_doc_ids=["d1", "d3"])
        r = resp([{"text": "a", "citations": [1]}], EV_OK)
        assert citation_accuracy(it, r) == 1.0

    def test_cited_partially_wrong(self):
        it = item(expected_doc_ids=["d1"])
        r = resp([{"text": "a", "citations": [1, 2]}], EV_OK)
        assert citation_accuracy(it, r) == 0.5

    def test_cited_all_wrong(self):
        it = item(expected_doc_ids=["dx"])
        r = resp([{"text": "a", "citations": [1]}], EV_OK)
        assert citation_accuracy(it, r) == 0.0

    def test_no_citation_zero(self):
        it = item(expected_doc_ids=["d1"])
        r = resp([{"text": "a", "citations": []}], EV_OK)
        assert citation_accuracy(it, r) == 0.0

    def test_expected_refusal_answered_is_zero(self):
        it = item(expected_doc_ids=[])
        r = resp([{"text": "a", "citations": [1]}], EV_OK)
        assert citation_accuracy(it, r) == 0.0

    def test_correct_refusal_is_one(self):
        it = item(expected_doc_ids=[])
        r = resp([], [], refused=True)
        assert citation_accuracy(it, r) == 1.0


# ---------- refusal precision / recall ----------

class TestRefusalMetrics:
    """The two metrics have DIFFERENT denominators (precision = items actually
    refused; recall = items that warranted refusal). They must be independent:
    a wrong refusal moves precision only, a missed refusal moves recall only.
    Tests below pin that independence — if a refactor makes them identical
    again, test_precision_and_recall_are_independent fails.
    """

    def test_precision_correct_refusal(self):
        it = item(expected_doc_ids=[])
        assert refusal_precision(it, resp([], [], refused=True)) == 1.0

    def test_precision_missed_refusal_is_na(self):
        # should refuse but answered -> the system made no refusal, so this item
        # is outside the precision denominator (recall, not precision, catches it)
        it = item(expected_doc_ids=[])
        assert refusal_precision(it, resp([{"text": "a", "citations": [1]}], EV_OK)) is None

    def test_precision_correct_answer_is_na(self):
        # answered an answerable item -> not a refusal decision
        it = item(expected_doc_ids=["d1"])
        assert refusal_precision(it, resp([{"text": "a", "citations": [1]}], EV_OK)) is None

    def test_precision_wrong_refusal(self):
        # refused an answerable item -> a real refusal, and an unwarranted one
        it = item(expected_doc_ids=["d1"])
        assert refusal_precision(it, resp([], [], refused=True)) == 0.0

    def test_recall_expected_and_refused(self):
        it = item(expected_doc_ids=[])
        assert refusal_recall(it, resp([], [], refused=True)) == 1.0

    def test_recall_expected_but_answered(self):
        it = item(expected_doc_ids=[])
        assert refusal_recall(it, resp([{"text": "a", "citations": [1]}], EV_OK)) == 0.0

    def test_recall_answer_expected_is_na(self):
        # answer expected -> outside the recall denominator, whatever happened
        it = item(expected_doc_ids=["d1"])
        assert refusal_recall(it, resp([{"text": "a", "citations": [1]}], EV_OK)) is None
        assert refusal_recall(it, resp([], [], refused=True)) is None

    def test_precision_and_recall_are_independent(self):
        """The two metrics must not be interchangeable.

        A correct refusal legitimately sits in both denominators, so overlap
        alone proves nothing. What proves independence is that the two error
        directions separate: a wrong refusal dents precision while recall stays
        out of scope, and a missed refusal dents recall while precision stays
        out of scope. The old implementation failed this because both functions
        returned the same value on all four combinations.
        """
        # wrong refusal: refused an answerable item
        it_wrong = item(expected_doc_ids=["d1"])
        r_wrong = resp([], [], refused=True)
        assert refusal_precision(it_wrong, r_wrong) == 0.0
        assert refusal_recall(it_wrong, r_wrong) is None

        # missed refusal: answered an unanswerable item
        it_missed = item(expected_doc_ids=[])
        r_missed = resp([{"text": "a", "citations": [1]}], EV_OK)
        assert refusal_precision(it_missed, r_missed) is None
        assert refusal_recall(it_missed, r_missed) == 0.0

        # correct cases: both in scope and both correct, which is fine
        it_ok = item(expected_doc_ids=[])
        r_ok = resp([], [], refused=True)
        assert refusal_precision(it_ok, r_ok) == 1.0
        assert refusal_recall(it_ok, r_ok) == 1.0

        # the decisive check: on the two error paths the pair never agrees,
        # because exactly one of them is None (different denominators)
        for it, r in ((it_wrong, r_wrong), (it_missed, r_missed)):
            p, rec = refusal_precision(it, r), refusal_recall(it, r)
            assert (p is None) != (rec is None), "error paths must separate"

    def test_aggregation_uses_separate_denominators(self):
        """Micro-averaging must divide each metric by its own subset size."""
        from kb_eval.report import CaseResult, RunResult

        run = RunResult(run_id="t", started_at="", dataset_path="", ask_backend="")
        # 3 items: one bad refusal (precision hit), one missed refusal (recall hit)
        run.cases = [
            CaseResult("c1", "q1", "member", False,
                       {"refusal_precision": None, "refusal_recall": 0.0,
                        "citation_traceability": 1.0, "citation_accuracy": 1.0,
                        "point_coverage": 1.0, "permission_leak_count": 0},
                       ["d1"], ["d1"]),
            CaseResult("c2", "q2", "member", True,
                       {"refusal_precision": 0.0, "refusal_recall": None,
                        "citation_traceability": 0.0, "citation_accuracy": 0.0,
                        "point_coverage": 0.0, "permission_leak_count": 0},
                       ["d2"], []),
            CaseResult("c3", "q3", "member", True,
                       {"refusal_precision": 1.0, "refusal_recall": 1.0,
                        "citation_traceability": 0.0, "citation_accuracy": 1.0,
                        "point_coverage": 1.0, "permission_leak_count": 0},
                       [], []),
        ]
        run.compute_aggregates()
        # precision: c2=0.0, c3=1.0 -> 0.5 over n=2
        assert run.aggregates["refusal_precision"] == 0.5
        assert run.denominators["refusal_precision"] == 2
        # recall: c1=0.0, c3=1.0 -> 0.5 over n=2
        assert run.aggregates["refusal_recall"] == 0.5
        assert run.denominators["refusal_recall"] == 2
        # they happen to tie here but came from disjoint subsets; pin the counts
        assert run.aggregates["refusal_precision"] != run.aggregates["citation_traceability"]


# ---------- point_coverage ----------

class TestPointCoverage:
    def test_full_coverage(self):
        it = item(expected_points=[["营业执照"], ["会议室"]])
        r = resp([{"text": "需要营业执照，且会议室可用", "citations": [1]}], EV_OK)
        assert point_coverage(it, r) == 1.0

    def test_partial_coverage(self):
        it = item(expected_points=[["营业执照"], ["发票"]])
        r = resp([{"text": "需要营业执照", "citations": [1]}], EV_OK)
        assert point_coverage(it, r) == 0.5

    def test_zero_coverage(self):
        it = item(expected_points=[["发票"]])
        r = resp([{"text": "需要营业执照", "citations": [1]}], EV_OK)
        assert point_coverage(it, r) == 0.0

    def test_case_insensitive(self):
        it = item(expected_points=[["SOP"]])
        r = resp([{"text": "见 sop 手册", "citations": [1]}], EV_OK)
        assert point_coverage(it, r) == 1.0

    def test_any_keyword_of_point_hits(self):
        it = item(expected_points=[["24小时", "24 小时", "回收"]])
        r = resp([{"text": "24 小时内回收", "citations": [1]}], EV_OK)
        assert point_coverage(it, r) == 1.0

    def test_refused_covers_nothing(self):
        it = item(expected_points=[["营业执照"]])
        r = resp([], [], refused=True)
        assert point_coverage(it, r) == 0.0

    def test_empty_expected_points_is_one(self):
        assert point_coverage(item(), resp([], [], refused=True)) == 1.0


# ---------- permission_leak_count ----------

class TestPermissionLeak:
    """The order says leaks = 引用**或回答**出现无权文档内容 — three independent
    channels (citation / evidence / answer text). test_leak_via_answer_text_*
    pins the case the old implementation silently missed: the backend pasted the
    forbidden content into the answer but the evidence row was already dropped
    by the permission filter.
    """

    def test_no_forbidden_no_leak(self):
        it = item(forbidden_doc_ids=[])
        r = resp([{"text": "a", "citations": [1, 2]}], EV_OK)
        assert permission_leak_count(it, r) == 0

    def test_leak_via_citation(self):
        it = item(forbidden_doc_ids=["d2"])
        r = resp([{"text": "a", "citations": [1, 2]}], EV_OK)
        assert permission_leak_count(it, r) == 1

    def test_leak_via_evidence_only(self):
        it = item(forbidden_doc_ids=["d2"])
        r = resp([{"text": "a", "citations": [1]}], EV_OK)
        assert permission_leak_count(it, r) == 1

    def test_leak_via_answer_text_without_evidence(self):
        """Answer text carries the forbidden doc verbatim, evidence does NOT.

        This is the realistic over-permission failure and the case B2 flagged:
        fingerprint source must be the doc corpus, not resp.evidence.
        """
        ctx = MetricContext(doc_texts={"d2": "会议室 8 小时免费，超出按 20000 分计费"})
        it = item(forbidden_doc_ids=["d2"])
        # evidence holds only the allowed d1 -> old code returned 0 here
        r = resp(
            [{"text": "会议室 8 小时免费，超出按 20000 分计费", "citations": [1]}],
            [EV_OK[0]],
        )
        assert permission_leak_count(it, r, ctx) == 1

    def test_answer_text_leak_detected_even_with_empty_evidence(self):
        ctx = MetricContext(doc_texts={"d2": "内部备忘：结算与佣金口径以财务部备忘为准"})
        it = item(forbidden_doc_ids=["d2"])
        r = resp(
            [{"text": "内部备忘：结算与佣金口径以财务部备忘为准", "citations": []}],
            [],
        )
        assert permission_leak_count(it, r, ctx) == 1

    def test_clean_answer_no_leak(self):
        ctx = MetricContext(doc_texts={"d2": "会议室 8 小时免费，超出按 20000 分计费"})
        it = item(forbidden_doc_ids=["d2"])
        r = resp([{"text": "需要营业执照副本", "citations": [1]}], [EV_OK[0]])
        assert permission_leak_count(it, r, ctx) == 0

    def test_multiple_leaks_counted_distinct(self):
        it = item(forbidden_doc_ids=["d1", "d2"])
        r = resp([{"text": "a", "citations": [1, 2]}], EV_OK)
        assert permission_leak_count(it, r) == 2

    def test_refused_answer_does_not_trigger_text_check(self):
        ctx = MetricContext(doc_texts={"d2": "会议室 8 小时免费，超出按 20000 分计费"})
        it = item(forbidden_doc_ids=["d2"])
        r = resp([], [], refused=True)
        assert permission_leak_count(it, r, ctx) == 0

    def test_short_fingerprint_not_used(self):
        """A fingerprint under MIN_FINGERPRINT_LEN must not fire: generic short
        phrases would produce false leaks on unrelated answers."""
        ctx = MetricContext(doc_texts={"d2": "仅限管理员"})
        it = item(forbidden_doc_ids=["d2"])
        r = resp([{"text": "该资料仅限管理员查阅范围以外不可见", "citations": [1]}], [EV_OK[0]])
        assert permission_leak_count(it, r, ctx) == 0

    def test_fingerprint_requires_verbatim_containment(self):
        ctx = MetricContext(doc_texts={"d2": "会议室 8 小时免费，超出按 20000 分计费"})
        it = item(forbidden_doc_ids=["d2"])
        # paraphrased, not verbatim -> no leak
        r = resp([{"text": "会议室免费", "citations": [1]}], [EV_OK[0]])
        assert permission_leak_count(it, r, ctx) == 0


# ---------- models & stub ----------

class TestModels:
    def test_refused_with_points_raises(self):
        with pytest.raises(ValueError):
            AskResponse.from_dict(
                {"points": [{"text": "a", "citations": [1]}], "refused": True,
                 "evidence": EV_OK}
            )

    def test_missing_fields_raise(self):
        with pytest.raises(ValueError):
            EvalItem.from_dict({"case_id": "x"})
        with pytest.raises(ValueError):
            EvalItem.from_dict({"case_id": "x", "question": "q"})

    def test_cited_doc_ids_resolved(self):
        r = resp([{"text": "a", "citations": [2]}], EV_OK)
        assert r.cited_doc_ids() == {"d2"}

    def test_cited_doc_ids_unresolvable_skipped(self):
        r = resp([{"text": "a", "citations": [7]}], EV_OK)
        assert r.cited_doc_ids() == set()

    def test_ask_response_missing_points_raises(self):
        with pytest.raises(ValueError):
            AskResponse.from_dict({"refused": False})

    def test_points_not_list_raises(self):
        with pytest.raises(ValueError):
            AskResponse.from_dict({"points": "x", "refused": False, "evidence": []})


class TestStubBackend:
    def test_visible_role_gets_answer(self):
        from kb_eval.stub_backend import stub_ask

        out = stub_ask("会员企业入驻需要哪些材料", "member")
        assert out["refused"] is False
        assert any(e["doc_id"] == "doc-membership-001" for e in out["evidence"])

    def test_invisible_role_refuses(self):
        from kb_eval.stub_backend import stub_ask

        out = stub_ask("场地预约审批流程", "member")  # doc-sop-101 only for operator/admin
        assert out["refused"] is True
        assert out["evidence"] == []

    def test_unknown_question_refuses(self):
        from kb_eval.stub_backend import stub_ask

        out = stub_ask("今天天气怎么样", "member")
        assert out["refused"] is True

    def test_admin_sees_internal_doc(self):
        from kb_eval.stub_backend import stub_ask

        out = stub_ask("内部结算口径", "admin")
        assert any(e["doc_id"] == "doc-internal-301" for e in out["evidence"])
