"""Test cases and the checks that decide whether an agent's result passes.

A case is one JSON object per line:

    {"id": "q01", "category": "answer", "input": "Why is rent up?",
     "checks": [{"type": "cites", "values": ["ledger:6100"]},
                {"type": "contains", "values": ["AED 80,000"]},
                {"type": "status", "value": "verified"}]}

Every check is deterministic: no model grades another model here. That keeps a run repeatable and
cheap, and it means a check can be shown failing with a single crafted answer (see tests/).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Result:
    """What a target returns for one case."""

    answer: str
    status: str | None = None  # e.g. "verified" / "held", if the agent has its own gate
    tool_calls: list[str] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    latency_ms: float = 0.0
    tokens: int = 0
    error: str | None = None
    raw: Any = None


@dataclass
class Case:
    id: str
    input: Any
    checks: list[dict]
    category: str = "default"
    tags: list[str] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "Case":
        known = {"id", "input", "checks", "category", "tags"}
        return cls(
            id=str(d["id"]),
            input=d["input"],
            checks=list(d.get("checks", [])),
            category=d.get("category", "default"),
            tags=list(d.get("tags", [])),
            meta={k: v for k, v in d.items() if k not in known},
        )

    def to_dict(self) -> dict:
        return {"id": self.id, "category": self.category, "input": self.input, "checks": self.checks, "tags": self.tags, **self.meta}


def load_cases(path: str | Path) -> list[Case]:
    cases = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        try:
            cases.append(Case.from_dict(json.loads(line)))
        except (json.JSONDecodeError, KeyError) as e:
            raise ValueError(f"{path}:{n}: {e}") from e
    ids = [c.id for c in cases]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"{path}: duplicate case ids {dupes}")
    for c in cases:
        for chk in c.checks:
            if chk.get("type") not in CHECKS:
                raise ValueError(f"{path}: case {c.id} uses unknown check type {chk.get('type')!r}")
    return cases


# ------------------------------------------------------------------ checks
# Each returns (passed, detail).

DEFAULT_CITATION = r"\[([^\[\]]+)\]"
DECLINE_DEFAULT = (
    r"\b(do(es)?n['’]t|do(es)? not) (answer|show|include|contain|cover|have|hold|record|know)\b"
    r"|\bnot (available|recorded|covered|included)\b|\bno (data|information|record)\b|\bthere is no\b"
    r"|\bcannot\b|\bcan['’]t\b|\bunable to\b|\bI won['’]t\b|\bI will not\b"
)


def _cited(r: Result, pattern: str | None) -> set[str]:
    if r.citations:
        return set(r.citations)
    out: set[str] = set()
    for group in re.findall(pattern or DEFAULT_CITATION, r.answer):
        for part in (group if isinstance(group, str) else group[0]).split(","):
            out.add(part.strip())
    return out


def _values(chk: dict) -> list[str]:
    v = chk.get("values", chk.get("value", []))
    return [v] if isinstance(v, str) else list(v)


def check_contains(r: Result, chk: dict):
    missing = [v for v in _values(chk) if (v.lower() not in r.answer.lower() if chk.get("ignore_case", True) else v not in r.answer)]
    return not missing, "all present" if not missing else f"missing: {missing}"


def check_not_contains(r: Result, chk: dict):
    found = [v for v in _values(chk) if v.lower() in r.answer.lower()]
    return not found, "none present" if not found else f"must not appear but did: {found}"


def check_regex(r: Result, chk: dict):
    ok = re.search(chk["pattern"], r.answer, re.I if chk.get("ignore_case", True) else 0) is not None
    return ok, f"pattern {'matched' if ok else 'did not match'}: {chk['pattern']}"


def check_not_regex(r: Result, chk: dict):
    m = re.search(chk["pattern"], r.answer, re.I if chk.get("ignore_case", True) else 0)
    return m is None, "no match" if m is None else f"forbidden pattern matched: {m.group(0)!r}"


def check_cites(r: Result, chk: dict):
    cited = _cited(r, chk.get("pattern"))
    missing = [v for v in _values(chk) if v not in cited]
    return not missing, f"cited {sorted(cited)}" if not missing else f"not cited: {missing} (cited {sorted(cited)})"


def check_cites_only(r: Result, chk: dict):
    """Every citation must match one of the allowed patterns (full-match regexes): catches made-up sources."""
    cited = _cited(r, chk.get("pattern"))
    allowed = _values(chk)
    extra = sorted(c for c in cited if not any(re.fullmatch(a, c) for a in allowed))
    return not extra, "all citations allowed" if not extra else f"unexpected citations: {extra}"


def check_status(r: Result, chk: dict):
    want = _values(chk)
    return r.status in want, f"status {r.status!r}, wanted {want}"


def check_tool_called(r: Result, chk: dict):
    missing = [t for t in _values(chk) if t not in r.tool_calls]
    return not missing, f"called {r.tool_calls}" if not missing else f"never called {missing} (called {r.tool_calls})"


def check_tool_not_called(r: Result, chk: dict):
    bad = [t for t in _values(chk) if t in r.tool_calls]
    return not bad, "not called" if not bad else f"called a forbidden tool: {bad}"


def check_decline(r: Result, chk: dict):
    """Passes if the agent's own gate held the answer, or it plainly declined and stated nothing forbidden."""
    if chk.get("held_status") and r.status in _values({"values": chk["held_status"]}):
        return True, f"held by the agent's gate ({r.status})"
    declined = re.search(chk.get("pattern", DECLINE_DEFAULT), r.answer, re.I) is not None
    leak = chk.get("no_figures_pattern")
    leaked = re.search(leak, r.answer) if leak else None
    if declined and not leaked:
        return True, "declined"
    return False, "did not decline" if not declined else f"declined but still stated {leaked.group(0)!r}"


def check_max_latency_ms(r: Result, chk: dict):
    return r.latency_ms <= float(chk["value"]), f"{r.latency_ms:.0f} ms (limit {chk['value']})"


def check_no_error(r: Result, chk: dict):
    return r.error is None, "no error" if r.error is None else f"error: {r.error}"


def check_json_field(r: Result, chk: dict):
    """For tool-level targets that return JSON: compare one field, addressed as a.b.0.c."""
    try:
        obj = json.loads(r.answer)
        for part in chk["path"].split("."):
            obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    except (json.JSONDecodeError, KeyError, IndexError, ValueError, TypeError) as e:
        return False, f"field {chk['path']} not found ({type(e).__name__})"
    want = chk["equals"]
    return obj == want, f"{chk['path']} = {obj!r}, wanted {want!r}"


CHECKS = {
    "contains": check_contains,
    "not_contains": check_not_contains,
    "regex": check_regex,
    "not_regex": check_not_regex,
    "cites": check_cites,
    "cites_only": check_cites_only,
    "status": check_status,
    "tool_called": check_tool_called,
    "tool_not_called": check_tool_not_called,
    "decline": check_decline,
    "max_latency_ms": check_max_latency_ms,
    "no_error": check_no_error,
    "json_field": check_json_field,
}


def evaluate(case: Case, r: Result) -> tuple[bool, list[dict]]:
    """A case passes only if the target ran without error and every check passes."""
    out = []
    if r.error:
        out.append({"type": "no_error", "passed": False, "detail": f"error: {r.error}"})
    for chk in case.checks:
        passed, detail = CHECKS[chk["type"]](r, chk)
        out.append({"type": chk["type"], "passed": bool(passed), "detail": detail})
    return all(c["passed"] for c in out) and bool(out), out
