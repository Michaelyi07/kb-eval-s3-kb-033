"""kb-eval CLI entry point.

Usage:
    python -m kb_eval run --dataset fixtures/dataset/dataset.jsonl \
        --report-md report.md --report-json report.json
    python -m kb_eval compare --baseline report.json --current report2.json \
        --compare-md compare.md [--tolerance-pp 2.0]

Exit codes:
    0  gate passed
    1  gate violated (leaks > 0, or regression beyond tolerance in compare)
    2  usage / IO error
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# Windows GBK 代码页兜底（仓库 AGENTS.md 铁律 3：stdout 交付程序强制 UTF-8）
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from kb_eval.ask_client import AskClient, ReviewQueue
from kb_eval.compare import (
    DEFAULT_TOLERANCE_PP,
    compare_runs,
    compare_to_markdown,
    load_run,
)
from kb_eval.metrics import ALL_METRICS, MetricContext
from kb_eval.models import AskResponse, EvalItem
from kb_eval.report import CaseResult, RunResult, to_json, to_markdown


def _load_dataset(path: str) -> list[EvalItem]:
    items: list[EvalItem] = []
    try:
        with open(path, encoding="utf-8") as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    items.append(EvalItem.from_dict(json.loads(line)))
                except (ValueError, json.JSONDecodeError) as e:
                    raise SystemExit(f"dataset line {lineno}: {e}")
    except OSError as e:
        print(f"[kb-eval] IO error: cannot read dataset {path}: {e}", file=sys.stderr)
        raise SystemExit(2)
    return items


def _load_fingerprints(doc_corpus: str = "") -> dict[str, str]:
    """doc_id -> full text, used as the answer-text fingerprint corpus.

    Annotation-side corpus for the leak check (the answer itself stays
    black-box). Two sources, in priority order:

    1. --doc-corpus / KB_DOC_CORPUS: a JSON file {"doc_id": "full text", ...}
       or [{"doc_id": ..., "text": ...}, ...]. REQUIRED in practice when
       --ask-url points at a real endpoint: forbidden_doc_ids there are real
       doc ids, and without their text the answer-text channel cannot fire.
    2. fallback: the stub fixture corpus, which only covers stub doc ids.

    Returns {} when nothing is available; the leak check then covers the
    citation and evidence channels only, which the run report states explicitly.
    """
    path = doc_corpus or os.environ.get("KB_DOC_CORPUS") or ""
    if path:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v or "") for k, v in raw.items()}
        if isinstance(raw, list):
            return {
                str(d["doc_id"]): str(d.get("text") or "")
                for d in raw
                if isinstance(d, dict) and d.get("doc_id")
            }
        raise ValueError(f"doc corpus {path}: expected an object or a list of documents")
    from kb_eval.stub_backend import corpus_doc_texts

    try:
        return corpus_doc_texts()
    except (OSError, ValueError, KeyError):
        return {}


def cmd_run(args: argparse.Namespace) -> int:
    items = _load_dataset(args.dataset)
    if not items:
        print("dataset is empty", file=sys.stderr)
        return 2
    fingerprints = _load_fingerprints(args.doc_corpus)
    ctx = MetricContext(doc_texts=fingerprints)
    # State the leak-coverage plainly: without doc text the answer-text channel
    # cannot fire, and a silent downgrade would read as "no leaks found".
    missing_forbidden = sorted(
        {d for it in items for d in it.forbidden_doc_ids if d not in fingerprints}
    )
    if missing_forbidden:
        print(
            "[kb-eval] WARN: no corpus text for forbidden doc(s) "
            f"{', '.join(missing_forbidden[:5])}"
            f"{' ...' if len(missing_forbidden) > 5 else ''} — the answer-text "
            "leak channel cannot score them (citation/evidence channels still do). "
            "Pass --doc-corpus with a doc_id -> text corpus.",
            file=sys.stderr,
        )
    client = AskClient(ask_url=args.ask_url)
    queue = ReviewQueue(Path(args.review_queue))
    run = RunResult(
        run_id=args.run_id or time.strftime("run_%Y%m%d_%H%M%S"),
        started_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        dataset_path=args.dataset,
        ask_backend=args.ask_url or "in-process stub (fixtures/kb_stub_corpus.json)",
        review_queue_path=args.review_queue,
        leak_fingerprint_docs=len(fingerprints),
    )
    t0 = time.monotonic()
    for item in items:
        raw = client.ask(item.question, item.asker_role)
        queue.register(item.case_id, item.question, item.asker_role, raw)
        try:
            resp = AskResponse.from_dict(raw)
        except ValueError as e:
            print(f"{item.case_id}: ask response contract violation: {e}", file=sys.stderr)
            return 2
        metrics = {name: fn(item, resp, ctx) for name, fn in ALL_METRICS.items()}
        run.cases.append(
            CaseResult(
                case_id=item.case_id,
                question=item.question,
                asker_role=item.asker_role,
                refused=resp.refused,
                metrics=metrics,
                expected_doc_ids=item.expected_doc_ids,
                cited_doc_ids=sorted(resp.cited_doc_ids()),
            )
        )
    run.elapsed_s = time.monotonic() - t0
    run.compute_aggregates()

    Path(args.report_md).write_text(to_markdown(run), encoding="utf-8")
    Path(args.report_json).write_text(to_json(run), encoding="utf-8")
    print(f"[kb-eval] run {run.run_id}: {len(run.cases)} cases, "
          f"leaks={run.aggregates['permission_leak_count']}")
    for k in run.aggregates:
        v = run.aggregates[k]
        den = run.denominators.get(k, len(run.cases))
        if k == "permission_leak_count":
            print(f"  {k}: {v}")
        elif den == 0:
            print(f"  {k}: n/a (no applicable item)")
        else:
            print(f"  {k}: {float(v)*100:.1f}% (n={den})")

    # CI gate for a single run: leaks must be 0
    run_json = json.loads(to_json(run))
    from kb_eval.compare import gate_run

    violations = gate_run(run_json)
    for v in violations:
        print(f"[kb-eval] GATE: {v}", file=sys.stderr)
    return 1 if violations else 0


def cmd_compare(args: argparse.Namespace) -> int:
    baseline = load_run(args.baseline)
    current = load_run(args.current)
    cmp = compare_runs(baseline, current, tolerance_pp=args.tolerance_pp)
    md = compare_to_markdown(cmp, args.baseline, args.current)
    if args.compare_md:
        Path(args.compare_md).write_text(md, encoding="utf-8")
    if args.compare_json:
        Path(args.compare_json).write_text(
            json.dumps(cmp, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    print(md)
    for v in cmp["violations"]:
        print(f"[kb-eval] GATE: {v}", file=sys.stderr)
    return 0 if cmp["passed"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="kb-eval", description="知识问答评测 CLI（S3-KB-033）")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="运行一次评测")
    r.add_argument("--dataset", required=True, help="评测集 JSONL 路径")
    r.add_argument("--report-md", default="report.md")
    r.add_argument("--report-json", default="report.json")
    r.add_argument("--ask-url", default="", help="/api/kb/ask 测试环境地址；留空用内置桩")
    r.add_argument("--review-queue", default="review_queue.jsonl",
                   help="AI 复核队列登记文件（仅本地测试环境）")
    r.add_argument("--run-id", default="")
    r.add_argument("--doc-corpus", default="",
                   help="文档正文语料（JSON：{doc_id: text} 或 [{doc_id,text}]），"
                        "用于权限泄露的「回答原文」指纹通道；缺省用桩语料，"
                        "接真实 --ask-url 时必须显式提供。也可用 KB_DOC_CORPUS。")

    c = sub.add_parser("compare", help="对比两次运行")
    c.add_argument("--baseline", required=True, help="基线运行 report.json")
    c.add_argument("--current", required=True, help="本次运行 report.json")
    c.add_argument("--compare-md", default="compare.md")
    c.add_argument("--compare-json", default="")
    c.add_argument("--tolerance-pp", type=float, default=DEFAULT_TOLERANCE_PP,
                   help="指标退步容忍度（百分点，默认 2.0）")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "run":
            return cmd_run(args)
        return cmd_compare(args)
    except SystemExit as e:
        # _load_dataset raises SystemExit(str) for contract violations: Python
        # would turn it into exit 1, but README promises 2 = 用法/IO/契约错误.
        if isinstance(e.code, str):
            print(f"[kb-eval] {e.code}", file=sys.stderr)
            return 2
        raise
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"[kb-eval] IO/parse/contract error: {e}", file=sys.stderr)
        return 2


def cli() -> None:
    """console_scripts entry point (pyproject: kb-eval = kb_eval.__main__:cli)."""
    raise SystemExit(main())


if __name__ == "__main__":
    raise SystemExit(main())
