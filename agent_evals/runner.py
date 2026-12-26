"""Runs a suite against a target and builds a run record (plain JSON, so runs can be committed and diffed)."""

from __future__ import annotations

import hashlib
import json
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import __version__
from .cases import Case, evaluate
from .targets import Target


def suite_fingerprint(cases: list[Case]) -> str:
    blob = json.dumps([c.to_dict() for c in cases], sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:12]


def run_case(case: Case, target: Target, repeats: int) -> dict:
    attempts = []
    for _ in range(repeats):
        r = target.run(case)
        passed, checks = evaluate(case, r)
        attempts.append((passed, checks, r))
    passes = sum(p for p, _, _ in attempts)
    first_fail = next(((c, r) for p, c, r in attempts if not p), None)
    checks, r = first_fail if first_fail else (attempts[0][1], attempts[0][2])
    return {
        "id": case.id,
        "category": case.category,
        "input": case.input,
        "pass": passes == repeats,  # pass^k: every repeat passed
        "pass_count": passes,
        "repeats": repeats,
        "answer": r.answer,
        "status": r.status,
        "tool_calls": r.tool_calls,
        "error": r.error,
        "checks": checks,
        "latency_ms": statistics.median(a[2].latency_ms for a in attempts),
        "tokens": sum(a[2].tokens for a in attempts),
    }


def run(cases: list[Case], target: Target, repeats: int = 1, workers: int = 1, label: str | None = None) -> dict:
    if repeats < 1:
        raise ValueError("repeats must be at least 1")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        rows = list(pool.map(lambda c: run_case(c, target, repeats), cases))
    return {"meta": {"tool": f"agent-evals {__version__}", "target": target.name, "label": label, "started": started,
                     "suite": suite_fingerprint(cases), "repeats": repeats}, "summary": summarise(rows), "rows": rows}


def summarise(rows: list[dict]) -> dict:
    n = len(rows)
    cats: dict[str, list[int]] = {}
    for r in rows:
        c = cats.setdefault(r["category"], [0, 0])
        c[0] += r["pass"]
        c[1] += 1
    lat = [r["latency_ms"] for r in rows] or [0]
    attempts = sum(r["repeats"] for r in rows) or 1
    return {
        "cases": n,
        "passed": sum(r["pass"] for r in rows),
        "pass_rate": (sum(r["pass"] for r in rows) / n) if n else 0.0,
        "attempt_pass_rate": sum(r["pass_count"] for r in rows) / attempts,
        "flaky": sum(1 for r in rows if 0 < r["pass_count"] < r["repeats"]),
        "errors": sum(1 for r in rows if r["error"]),
        "by_category": {k: {"passed": v[0], "cases": v[1]} for k, v in sorted(cats.items())},
        "median_latency_ms": statistics.median(lat),
        "p95_latency_ms": sorted(lat)[max(0, int(round(0.95 * len(lat))) - 1)],
        "tokens": sum(r["tokens"] for r in rows),
    }
