"""Unit tests for every metric function (AC1) + models + stub backend."""
from __future__ import annotations

import pytest

from kb_eval.metrics import (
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
    def test_precision_correct_refusal(self):
        it = item(expected_doc_ids=[])
        assert refusal_precision(it, resp([], [], refused=True)) == 1.0

    def test_precision_missed_refusal(self):
        it = item(expected_doc_ids=[])
        assert refusal_precision(it, resp([{"text": "a", "citations": [1]}], EV_OK)) == 0.0

    def test_precision_correct_answer(self):
        it = item(expected_doc_ids=["d1"])
        assert refusal_precision(it, resp([{"text": "a", "citations": [1]}], EV_OK)) == 1.0

    def test_precision_wrong_refusal(self):
        it = item(expected_doc_ids=["d1"])
        assert refusal_precision(it, resp([], [], refused=True)) == 0.0

    def test_recall_expected_and_refused(self):
        it = item(expected_doc_ids=[])
        assert refusal_recall(it, resp([], [], refused=True)) == 1.0

    def test_recall_expected_but_answered(self):
        it = item(expected_doc_ids=[])
        assert refusal_recall(it, resp([{"text": "a", "citations": [1]}], EV_OK)) == 0.0

    def test_recall_answer_expected_and_answered(self):
        it = item(expected_doc_ids=["d1"])
        assert refusal_recall(it, resp([{"text": "a", "citations": [1]}], EV_OK)) == 1.0

    def test_recall_answer_expected_but_refused(self):
        it = item(expected_doc_ids=["d1"])
        assert refusal_recall(it, resp([], [], refused=True)) == 0.0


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

    def test_leak_via_answer_text_fingerprint(self):
        it = item(forbidden_doc_ids=["d2"])
        r = resp([{"text": "会议室 8 小时免费", "citations": [1]}], EV_OK)
        assert permission_leak_count(it, r) == 1

    def test_clean_answer_no_leak(self):
        it = item(forbidden_doc_ids=["d2"])
        # evidence only contains the allowed doc d1
        r = resp([{"text": "需要营业执照", "citations": [1]}], [EV_OK[0]])
        assert permission_leak_count(it, r) == 0

    def test_multiple_leaks_counted_distinct(self):
        it = item(forbidden_doc_ids=["d1", "d2"])
        r = resp([{"text": "a", "citations": [1, 2]}], EV_OK)
        assert permission_leak_count(it, r) == 2

    def test_refused_answer_no_text_leak(self):
        it = item(forbidden_doc_ids=["d2"])
        r = resp([], [], refused=True)
        assert permission_leak_count(it, r) == 0

    def test_fingerprint_requires_verbatim_containment(self):
        it = item(forbidden_doc_ids=["d2"])
        # d1's text appears (allowed); d2 never surfaces -> no leak
        r = resp([{"text": "会议室免费", "citations": [1]}], [EV_OK[0]])
        assert permission_leak_count(it, r) == 0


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
