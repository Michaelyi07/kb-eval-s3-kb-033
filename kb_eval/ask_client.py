"""Ask client + test-environment stub for /api/kb/ask.

Order S3-KB-033: 评测只调用测试环境接口；依赖其他工单的接口时，用接口桩或
mock 先行，并在 README 写明对接点。So the default backend is a deterministic
in-process stub (fixtures/kb_ask_stub.py data); a real test-environment HTTP
endpoint can be plugged via --ask-url / KB_ASK_URL without code changes.

The stub also registers every generated answer into a local AI-review-queue
file (never sent outside; order: 产生的回答登记在测试环境的 AI 复核队列).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from kb_eval.models import AskResponse

STUB_TIMEOUT_S = 30


class AskClient:
    """Calls /api/kb/ask with the item's asker_role, or delegates to the stub."""

    def __init__(self, ask_url: str | None = None, timeout_s: int = STUB_TIMEOUT_S):
        self.ask_url = ask_url or os.environ.get("KB_ASK_URL") or ""
        self.timeout_s = timeout_s

    def ask(self, question: str, asker_role: str) -> dict:
        if not self.ask_url:
            from kb_eval.stub_backend import stub_ask

            return stub_ask(question, asker_role)
        payload = json.dumps({"question": question, "asker_role": asker_role}).encode("utf-8")
        req = urllib.request.Request(
            self.ask_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
            return json.loads(r.read().decode("utf-8"))


class ReviewQueue:
    """File-backed AI-review-queue registration (test environment only)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def register(self, case_id: str, question: str, asker_role: str, response: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "case_id": case_id,
            "question": question,
            "asker_role": asker_role,
            "response": response,
            "queued_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
