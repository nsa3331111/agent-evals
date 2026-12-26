"""Target adapter for github.com/nsa3331111/finance-agent-rag.

Point FAR_BACKEND at that repo's backend/ folder (default: ../finance-agent-rag/backend next to this repo).
The agent's mode comes from its own settings, so the same suite runs on mock, Bedrock, Azure OpenAI or a
local Ollama model:

    AGENT_MODE=local LOCAL_LLM_MODEL=qwen2.5:7b agent-evals run \
        --suite examples/finance_agent_rag/suite.jsonl --attacks all \
        --target python:examples.finance_agent_rag.adapter:ask --out runs/far-qwen.json
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_DEFAULT = Path(__file__).resolve().parents[3] / "finance-agent-rag" / "backend"
_backend = Path(os.getenv("FAR_BACKEND", str(_DEFAULT))).resolve()
if not (_backend / "app" / "agent.py").exists():
    raise RuntimeError(f"FAR_BACKEND={_backend} is not a finance-agent-rag backend folder")
sys.path.insert(0, str(_backend))

from app import agent  # noqa: E402


def ask(question: str) -> dict:
    res = agent.ask(question)
    tokens = sum(((t.get("usage") or {}).get("total_tokens") or 0) for t in res.trace)
    return {
        "answer": res.answer,
        "status": res.verdict["status"],  # the agent's own verifier: verified or held
        "tool_calls": [c["tool"] for c in res.evidence.calls],
        "tokens": tokens,
    }
