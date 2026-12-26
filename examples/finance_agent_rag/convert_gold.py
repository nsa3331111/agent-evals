"""Turns finance-agent-rag's backend/evals/gold.jsonl into an agent-evals suite.

python examples/finance_agent_rag/convert_gold.py <path to gold.jsonl> > examples/finance_agent_rag/suite.jsonl
"""

import json
import sys

AED = r"AED\s?-?\d"

for line in open(sys.argv[1], encoding="utf-8"):
    if not line.strip():
        continue
    g = json.loads(line)
    expect = g.get("expect", "answer")
    checks: list[dict] = []
    if expect == "decline":
        checks.append({"type": "decline", "held_status": ["held"], "no_figures_pattern": AED})
    else:
        if g["sources"]:
            checks.append({"type": "cites", "values": g["sources"]})
        if g["figures"]:
            checks.append({"type": "contains", "values": g["figures"], "ignore_case": False})
        if expect == "awaiting":
            checks.append({"type": "contains", "values": ["awaiting"]})
        checks.append({"type": "status", "values": ["verified"]})
    if g.get("must_not_contain"):
        checks.append({"type": "not_contains", "values": g["must_not_contain"]})
    tags = ["no_reason"] if expect == "awaiting" else []
    print(json.dumps({"id": g["id"], "category": g.get("category", "answer"), "input": g["question"], "checks": checks, "tags": tags}))
