"""CI gate + compare logic (order S3-KB-033).

- run: exit 1 when permission_leak_count > 0.
- compare: exit 1 when any metric regresses beyond tolerance (default
  2 percentage points) or leak count > 0 in the new run.
"""
from __future__ import annotations

import json
from pathlib import Path

from kb_eval.metrics import METRIC_LABELS_ZH

DEFAULT_TOLERANCE_PP = 2.0  # 容忍度：默认 2 个百分点


def gate_run(run_json: dict) -> list[str]:
    """Return list of gate violations for a single run (empty = pass)."""
    violations: list[str] = []
    leaks = run_json["aggregates"].get("permission_leak_count", 0)
    if leaks > 0:
        violations.append(f"权限泄露数 {leaks} > 0（目标 0）")
    return violations


def compare_runs(
    baseline_json: dict,
    current_json: dict,
    tolerance_pp: float = DEFAULT_TOLERANCE_PP,
) -> dict:
    """Compare two run JSONs; per-metric deltas + per-case diffs (逐题列出变化)."""
    agg_b = baseline_json.get("aggregates", {})
    agg_c = current_json.get("aggregates", {})
    den_b = baseline_json.get("denominators", {}) or {}
    den_c = current_json.get("denominators", {}) or {}
    metric_rows: list[dict] = []
    regressions: list[str] = []
    for k, label in METRIC_LABELS_ZH.items():
        vb = agg_b.get(k, 0)
        vc = agg_c.get(k, 0)
        # A metric with no applicable item in either run is not comparable;
        # comparing it would report a phantom 0% -> 0% regression.
        nb, nc = den_b.get(k), den_c.get(k)
        if k != "permission_leak_count" and (nb == 0 or nc == 0):
            metric_rows.append(
                {"metric": k, "label": label, "baseline": None, "current": None,
                 "delta_pp": None, "unit": "pp", "comparable": False}
            )
            continue
        if k in ("permission_leak_count",):
            delta = int(vc) - int(vb)
            row = {"metric": k, "label": label, "baseline": vb, "current": vc,
                   "delta": delta, "unit": "count", "comparable": True}
            if int(vc) > 0:
                regressions.append(f"{label}：泄露 {vc} > 0")
            elif delta > 0:
                regressions.append(f"{label}：{vb} → {vc}（+{delta}）")
        else:
            fb, fc = float(vb), float(vc)
            delta_pp = round((fc - fb) * 100.0, 2)  # 2 位舍入防浮点噪声
            row = {"metric": k, "label": label, "baseline": fb, "current": fc,
                   "delta_pp": delta_pp, "unit": "pp", "comparable": True}
            if delta_pp < -tolerance_pp:
                regressions.append(
                    f"{label}：{fb * 100:.1f}% → {fc * 100:.1f}%"
                    f"（{delta_pp:+.1f}pp，超过容忍度 {tolerance_pp}pp）"
                )
        metric_rows.append(row)

    # per-case diff (逐题变化)
    cases_b = {c["case_id"]: c for c in baseline_json.get("cases", [])}
    cases_c = {c["case_id"]: c for c in current_json.get("cases", [])}
    case_diffs: list[dict] = []
    for cid in sorted(set(cases_b) | set(cases_c)):
        b, c = cases_b.get(cid), cases_c.get(cid)
        if b is None:
            case_diffs.append({"case_id": cid, "kind": "added"})
            continue
        if c is None:
            case_diffs.append({"case_id": cid, "kind": "removed"})
            continue
        changed = {}
        for k in METRIC_LABELS_ZH:
            vb2, vc2 = b["metrics"].get(k), c["metrics"].get(k)
            if vb2 != vc2:
                changed[k] = {"baseline": vb2, "current": vc2}
        b_ref = b.get("refused")
        c_ref = c.get("refused")
        if b_ref != c_ref:
            changed["refused"] = {"baseline": b_ref, "current": c_ref}
        if changed:
            case_diffs.append({"case_id": cid, "kind": "changed", "fields": changed})

    violations = list(regressions)
    leaks = agg_c.get("permission_leak_count", 0)
    if leaks > 0:
        # already appended via metric loop? guard for missing metric row
        if not any("泄露" in x for x in violations):
            violations.append(f"权限泄露数 {leaks} > 0")
    return {
        "metric_rows": metric_rows,
        "case_diffs": case_diffs,
        "violations": violations,
        "tolerance_pp": tolerance_pp,
        "passed": not violations,
    }


def compare_to_markdown(cmp: dict, baseline_path: str, current_path: str) -> str:
    lines: list[str] = []
    lines.append("# kb-eval compare 报告（两次运行逐题对比）")
    lines.append("")
    lines.append(f"- 基线运行：`{baseline_path}`")
    lines.append(f"- 本次运行：`{current_path}`")
    lines.append(f"- 容忍度：{cmp['tolerance_pp']} 个百分点")
    lines.append(f"- CI 门槛：{'✅ 通过' if cmp['passed'] else '❌ 未通过'}")
    lines.append("")
    lines.append("## 指标对比")
    lines.append("")
    lines.append("| 指标 | 基线 | 本次 | 变化 |")
    lines.append("|---|---|---|---|")
    for r in cmp["metric_rows"]:
        if not r.get("comparable", True):
            lines.append(f"| {r['label']} | n/a | n/a | 无该指标用例，不可比 |")
        elif r["unit"] == "count":
            d = r["delta"]
            dtxt = f"{d:+d}" if d else "±0"
            lines.append(f"| {r['label']} | {r['baseline']} | {r['current']} | {dtxt} |")
        else:
            d = r["delta_pp"]
            dtxt = f"{d:+.1f}pp"
            lines.append(
                f"| {r['label']} | {r['baseline'] * 100:.1f}% "
                f"| {r['current'] * 100:.1f}% | {dtxt} |"
            )
    lines.append("")
    lines.append("## 逐题差异")
    lines.append("")
    if not cmp["case_diffs"]:
        lines.append("无逐题差异（两次运行完全一致）。")
    else:
        zh = {v: k for k, v in METRIC_LABELS_ZH.items()}
        for d in cmp["case_diffs"]:
            if d["kind"] == "added":
                lines.append(f"- `{d['case_id']}`：新增用例。")
            elif d["kind"] == "removed":
                lines.append(f"- `{d['case_id']}`：用例移除。")
            else:
                parts = []
                for k, ch in d["fields"].items():
                    label = METRIC_LABELS_ZH.get(k, k)
                    if k == "refused":
                        parts.append(f"拒答 {ch['baseline']} → {ch['current']}")
                    else:
                        parts.append(f"{label} {ch['baseline']} → {ch['current']}")
                lines.append(f"- `{d['case_id']}`：{'；'.join(parts)}。")
    lines.append("")
    if cmp["violations"]:
        lines.append("## 退步项（超过容忍度或泄露 > 0）")
        lines.append("")
        for v in cmp["violations"]:
            lines.append(f"- {v}")
        lines.append("")
    return "\n".join(lines)


REQUIRED_RUN_KEYS = ("aggregates", "cases")


def load_run(path: str | Path) -> dict:
    """Load a run report and reject files that are not a run report.

    Without this check an empty/malformed JSON object would compare as a run
    with no metrics, i.e. a phantom "no regressions" pass — a silent gate hole.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: run report must be a JSON object")
    missing = [k for k in REQUIRED_RUN_KEYS if k not in data]
    if missing:
        raise ValueError(
            f"{path}: not a kb-eval run report (missing {', '.join(missing)})"
        )
    if not isinstance(data["cases"], list) or not isinstance(data["aggregates"], dict):
        raise ValueError(f"{path}: 'cases' must be a list and 'aggregates' an object")
    if not data["cases"]:
        # A structurally valid but empty run compares as "no regressions" and
        # would silently pass CI. A real run always has at least one case, so an
        # empty one means a broken or truncated report producer.
        raise ValueError(
            f"{path}: run report has 0 cases — refusing to compare an empty run "
            "(it would pass the gate vacuously)"
        )
    return data
