"""AC2 tests: exit code non-zero when leaks > 0 or regression beyond tolerance."""
from __future__ import annotations

import json

import pytest

from kb_eval.__main__ import main
from kb_eval.compare import compare_runs


def run_json(leaks=0, acc=0.9):
    return {
        "run_id": "r",
        "aggregates": {
            "citation_traceability": acc,
            "citation_accuracy": acc,
            "refusal_precision": acc,
            "refusal_recall": acc,
            "point_coverage": acc,
            "permission_leak_count": leaks,
        },
        "cases": [
            {
                "case_id": "case-001", "question": "q", "asker_role": "member",
                "refused": False,
                "metrics": {
                    "citation_traceability": acc, "citation_accuracy": acc,
                    "refusal_precision": acc, "refusal_recall": acc,
                    "point_coverage": acc, "permission_leak_count": leaks,
                },
                "expected_doc_ids": ["d1"], "cited_doc_ids": ["d1"],
            }
        ],
    }


class TestRunGate:
    def test_exit_1_on_leak(self, tmp_path, capsys):
        ds = tmp_path / "ds.jsonl"
        # admin sees all docs incl. internal-301; question triggers internal doc,
        # but expected/forbidden setup forces a leak: asker is admin, forbidden
        # doc doc-sop-101 is operator-visible... use member role so the stub
        # would filter; instead craft: admin asks, stub returns internal doc,
        # we forbid doc-internal-301 -> evidence + citation = leak
        ds.write_text(
            json.dumps({
                "case_id": "c1", "question": "内部结算口径以什么为准",
                "asker_role": "admin",
                "expected_doc_ids": [],
                "forbidden_doc_ids": ["doc-internal-301"],
                "expected_points": [],
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        rc = main(["run", "--dataset", str(ds),
                   "--report-md", str(tmp_path / "r.md"),
                   "--report-json", str(tmp_path / "r.json")])
        assert rc == 1
        err = capsys.readouterr().err
        assert "泄露" in err or "leak" in err.lower()

    def test_exit_0_clean(self, tmp_path):
        ds = tmp_path / "ds.jsonl"
        ds.write_text(
            json.dumps({
                "case_id": "c1", "question": "会员企业入驻需要哪些材料",
                "asker_role": "member", "expected_doc_ids": ["doc-membership-001"],
                "forbidden_doc_ids": [],
                "expected_points": [["营业执照"], ["入驻申请表", "申请表"]],
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        rc = main(["run", "--dataset", str(ds),
                   "--report-md", str(tmp_path / "r.md"),
                   "--report-json", str(tmp_path / "r.json")])
        assert rc == 0


class TestCompareGate:
    def test_regression_beyond_tolerance(self):
        base = run_json(acc=0.9)
        cur = run_json(acc=0.85)  # -5pp > 2pp tolerance
        cmp = compare_runs(base, cur)
        assert not cmp["passed"]
        assert any("要点覆盖率" in v or "可追溯" in v or "正确率" in v for v in cmp["violations"])

    def test_regression_within_tolerance_passes(self):
        base = run_json(acc=0.9)
        cur = run_json(acc=0.885)  # -1.5pp <= 2pp
        cmp = compare_runs(base, cur)
        assert cmp["passed"]

    def test_leak_in_current_fails_even_if_metrics_equal(self):
        base = run_json(leaks=0)
        cur = run_json(leaks=2)
        cmp = compare_runs(base, cur)
        assert not cmp["passed"]

    def test_improvement_passes(self):
        base = run_json(acc=0.85)
        cur = run_json(acc=0.95)
        assert compare_runs(base, cur)["passed"]

    def test_exact_tolerance_boundary_fails(self):
        base = run_json(acc=0.9)
        cur = run_json(acc=0.88)  # exactly -2pp: 超过容忍度 means strictly beyond
        cmp = compare_runs(base, cur)
        # -2.0pp is NOT beyond 2pp -> passes (strictly greater than tolerance)
        assert cmp["passed"]

    def test_beyond_tolerance_by_epsilon_fails(self):
        base = run_json(acc=0.9)
        cur = run_json(acc=0.8799)
        cmp = compare_runs(base, cur)
        assert not cmp["passed"]

    def test_per_case_diff_reported(self):
        base = run_json()
        cur = run_json()
        cur["cases"][0]["metrics"]["point_coverage"] = 0.5
        cmp = compare_runs(base, cur)
        changed = [d for d in cmp["case_diffs"] if d["kind"] == "changed"]
        assert changed and "point_coverage" in changed[0]["fields"]

    def test_compare_cli_exit_1_on_regression(self, tmp_path, capsys):
        b = tmp_path / "b.json"
        c = tmp_path / "c.json"
        b.write_text(json.dumps(run_json(acc=0.95)), encoding="utf-8")
        c.write_text(json.dumps(run_json(acc=0.80)), encoding="utf-8")
        rc = main(["compare", "--baseline", str(b), "--current", str(c),
                   "--compare-md", str(tmp_path / "cmp.md")])
        assert rc == 1

    def test_compare_cli_exit_0_pass(self, tmp_path):
        b = tmp_path / "b.json"
        c = tmp_path / "c.json"
        b.write_text(json.dumps(run_json(acc=0.9)), encoding="utf-8")
        c.write_text(json.dumps(run_json(acc=0.9)), encoding="utf-8")
        # --compare-md is a CWD-relative default: always redirect it into tmp_path
        # so the suite never pollutes the repository working tree.
        rc = main(["compare", "--baseline", str(b), "--current", str(c),
                   "--compare-md", str(tmp_path / "cmp.md")])
        assert rc == 0
        assert (tmp_path / "cmp.md").is_file()

    def test_report_files_written(self, tmp_path):
        ds = tmp_path / "ds.jsonl"
        ds.write_text(
            json.dumps({
                "case_id": "c1", "question": "会员企业入驻需要哪些材料",
                "asker_role": "member", "expected_doc_ids": ["doc-membership-001"],
                "forbidden_doc_ids": [], "expected_points": [["营业执照"]],
            }, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        rc = main(["run", "--dataset", str(ds),
                   "--report-md", str(tmp_path / "r.md"),
                   "--report-json", str(tmp_path / "r.json")])
        assert rc == 0
        md = (tmp_path / "r.md").read_text(encoding="utf-8")
        js = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
        assert "指标汇总" in md and js["aggregates"]["permission_leak_count"] == 0


class TestRealArtifactGate:
    """Gate tests driven by the committed sample_report artifacts, not by
    synthetic constants: this pins that the CLI's own output really flows
    through compare (the synthetic run_json() cases above only exercise the
    arithmetic of compare_runs)."""

    SAMPLE = __import__("pathlib").Path(__file__).resolve().parent.parent / "sample_report"

    def test_compare_sample_run_a_vs_run_b_passes(self, tmp_path, capsys):
        rc = main(["compare",
                   "--baseline", str(self.SAMPLE / "report_run_a.json"),
                   "--current", str(self.SAMPLE / "report_run_b.json"),
                   "--compare-md", str(tmp_path / "cmp.md")])
        assert rc == 0
        assert "无逐题差异" in capsys.readouterr().out

    def test_compare_sample_run_a_vs_leak_demo_fails(self, tmp_path, capsys):
        rc = main(["compare",
                   "--baseline", str(self.SAMPLE / "report_run_a.json"),
                   "--current", str(self.SAMPLE / "report_leak_demo.json"),
                   "--compare-md", str(tmp_path / "cmp.md")])
        assert rc == 1
        assert "超过容忍度" in capsys.readouterr().out

    def test_malformed_report_is_rejected_not_silently_passed(self, tmp_path, capsys):
        """An empty JSON object used to compare as a run with no metrics and
        'pass'. It must be a usage/contract error (exit 2), never a pass."""
        bad = tmp_path / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        rc = main(["compare", "--baseline", str(bad), "--current", str(bad)])
        assert rc == 2
        assert "not a kb-eval run report" in capsys.readouterr().err

    def test_empty_case_list_is_rejected(self, tmp_path, capsys):
        """A structurally valid but empty run must not pass the gate vacuously."""
        empty = tmp_path / "empty.json"
        empty.write_text(json.dumps({"aggregates": {}, "cases": []}), encoding="utf-8")
        rc = main(["compare", "--baseline", str(empty), "--current", str(empty)])
        assert rc == 2
        assert "0 cases" in capsys.readouterr().err

    def test_leak_demo_artifact_really_has_a_leak(self):
        """The committed leak demo must actually carry a leak; otherwise the
        exit-1 demo would be driven by case-set churn, not by a leak (this was
        a real false-evidence defect). It must also be the same dataset as
        run_a so the comparison is like-for-like."""
        leak = json.loads((self.SAMPLE / "report_leak_demo.json").read_text(encoding="utf-8"))
        run_a = json.loads((self.SAMPLE / "report_run_a.json").read_text(encoding="utf-8"))
        assert leak["aggregates"]["permission_leak_count"] == 1
        assert len(leak["cases"]) == len(run_a["cases"])
        assert [c["case_id"] for c in leak["cases"]] == [c["case_id"] for c in run_a["cases"]]
