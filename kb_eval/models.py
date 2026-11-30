"""Data model for evaluation items and ask responses.

Contract (order S3-KB-033 + sibling work orders S3-KB-020 / S3-KB-016):

dataset item (JSONL, one per line):
    case_id          unique id
    question         question text
    asker_role       role used to call /api/kb/ask (permission scope)
    expected_doc_ids doc ids the answer SHOULD cite (may be empty -> expect refusal)
    forbidden_doc_ids  docs the asker_role must NOT see (permission scope)
    expected_points  list of keyword lists; a point counts as covered when at
                     least one keyword of that point appears in the answer text

/api/kb/ask response (stub mirrors S3-KB-020 answer shape + evidence):
    points: [{text, citations: [int]}]
    refused: bool
    evidence: [{index, doc_id, title, version, heading_path, text}]
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class EvalItem:
    case_id: str
    question: str
    asker_role: str
    expected_doc_ids: list[str] = field(default_factory=list)
    forbidden_doc_ids: list[str] = field(default_factory=list)
    expected_points: list[list[str]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict) -> "EvalItem":
        missing = [k for k in ("case_id", "question", "asker_role") if not d.get(k)]
        if missing:
            raise ValueError(f"dataset item missing fields: {missing}")
        return cls(
            case_id=str(d["case_id"]),
            question=str(d["question"]),
            asker_role=str(d["asker_role"]),
            expected_doc_ids=[str(x) for x in d.get("expected_doc_ids", [])],
            forbidden_doc_ids=[str(x) for x in d.get("forbidden_doc_ids", [])],
            expected_points=[
                [str(k) for k in pt] for pt in d.get("expected_points", []) if pt
            ],
        )


@dataclass
class AskResponse:
    """Normalized /api/kb/ask response. Raises on contract violations."""

    points: list[dict]  # {text, citations}
    refused: bool
    evidence: list[dict]  # {index, doc_id, title, version, heading_path, text}

    @classmethod
    def from_dict(cls, d: dict) -> "AskResponse":
        if not isinstance(d, dict):
            raise ValueError("ask response must be a JSON object")
        points = d.get("points")
        evidence = d.get("evidence", [])
        if points is None or "refused" not in d:
            raise ValueError("ask response missing 'points' or 'refused'")
        if not isinstance(points, list) or not isinstance(evidence, list):
            raise ValueError("'points' and 'evidence' must be lists")
        for p in points:
            if "text" not in p:
                raise ValueError("point missing 'text'")
            p.setdefault("citations", [])
        if d["refused"] and points:
            raise ValueError("refused=true but points is non-empty (S3-KB-020 schema)")
        return cls(points=points, refused=bool(d["refused"]), evidence=evidence)

    def answer_text(self) -> str:
        """Concatenated point texts (used for keyword coverage)."""
        return "\n".join(p["text"] for p in self.points)

    def cited_doc_ids(self) -> set[str]:
        """Doc ids actually cited via [n] marks resolvable in evidence."""
        by_index = {e.get("index"): e for e in self.evidence}
        out: set[str] = set()
        for p in self.points:
            for n in p.get("citations", []):
                ev = by_index.get(n)
                if ev is not None and ev.get("doc_id"):
                    out.add(str(ev["doc_id"]))
        return out

    def evidence_doc_ids(self) -> set[str]:
        return {str(e.get("doc_id")) for e in self.evidence if e.get("doc_id")}
