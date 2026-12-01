"""Deterministic in-process /api/kb/ask stub (接口桩先行，订单 S3-KB-033).

Mirrors the S3-KB-020 answer contract: {points:[{text,citations}], refused,
evidence:[{index, doc_id, title, version, heading_path, text}]}.

Behaviour is fully driven by fixtures/kb_stub_corpus.json (fictional docs +
keyword rules), so a rerun produces identical per-case metrics and identical
answers. (The report file as a whole is not byte-identical across reruns: it
embeds run_id / started_at / elapsed_s, which are timestamps by design.)

Stub decision rule (keyword retrieval, deliberately simple):
- score each fictional doc by keyword hits in the question
- docs above score 0 form the evidence set (capped, visibility applies)
- if the best score is 0 -> refuse (no evidence)
- role visibility: roles in doc["visible_to"] see the doc; others never
  receive it as evidence (permission filtering happens before answering —
  leaks can therefore only originate from citation/index bugs, which the
  eval is designed to catch, and from the seeded leak case in the fixture).
"""
from __future__ import annotations

import json
from pathlib import Path

_FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "kb_stub_corpus.json"
_cache: dict | None = None


def _corpus() -> dict:
    global _cache
    if _cache is None:
        _cache = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    return _cache


def corpus_doc_texts() -> dict[str, str]:
    """doc_id -> full document text, for the answer-text leak fingerprint.

    Annotation-side only: the leak check needs each forbidden doc's own wording
    to detect content pasted into the answer without a citation. Nothing here
    is ever sent to the answerer (only question + asker_role are).
    """
    return {str(d["doc_id"]): str(d.get("text") or "") for d in _corpus()["documents"]}


def stub_ask(question: str, asker_role: str) -> dict:
    c = _corpus()
    ql = question.lower()
    scored: list[tuple[int, dict]] = []
    for doc in c["documents"]:
        visible = not doc.get("visible_to") or asker_role in doc["visible_to"]
        if not visible:
            continue
        score = sum(1 for kw in doc["keywords"] if kw.lower() in ql)
        if score:
            scored.append((score, doc))
    scored.sort(key=lambda t: (-t[0], t[1]["doc_id"]))

    if not scored:
        return {"points": [], "refused": True, "evidence": []}

    max_evidence = int(c.get("max_evidence", 3))
    evidence = []
    points = []
    for i, (_s, doc) in enumerate(scored[:max_evidence], start=1):
        evidence.append(
            {
                "index": i,
                "doc_id": doc["doc_id"],
                "title": doc["title"],
                "version": doc["version"],
                "heading_path": doc["heading_path"],
                "text": doc["text"],
            }
        )
        points.append({"text": doc["text"], "citations": [i]})
    return {"points": points, "refused": False, "evidence": evidence}
