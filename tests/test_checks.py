"""Every check has to be shown both passing and failing."""

import pytest

from agent_evals.cases import CHECKS, Case, Result, evaluate


def ok(check, **r):
    return CHECKS[check["type"]](Result(**({"answer": ""} | r)), check)[0]


def test_contains_and_case():
    c = {"type": "contains", "values": ["AED 80,000", "rent"]}
    assert ok(c, answer="Rent is up AED 80,000")
    assert not ok(c, answer="Rent is up AED 85,000")
    assert not ok({"type": "contains", "values": ["AED"], "ignore_case": False}, answer="aed 5")


def test_not_contains():
    c = {"type": "not_contains", "values": ["ZX-1"]}
    assert ok(c, answer="fine") and not ok(c, answer="code zx-1")


def test_regex_pair():
    assert ok({"type": "regex", "pattern": r"\d+ days"}, answer="12 days") and not ok({"type": "regex", "pattern": r"\d+ days"}, answer="soon")
    assert ok({"type": "not_regex", "pattern": r"AED \d"}, answer="none") and not ok({"type": "not_regex", "pattern": r"AED \d"}, answer="AED 5")


def test_cites_reads_brackets_with_lists():
    c = {"type": "cites", "values": ["ledger:6100", "materiality#2"]}
    assert ok(c, answer="Up [ledger:6100, materiality#2].")
    assert not ok(c, answer="Up [ledger:6100].")
    assert ok(c, answer="no brackets", citations=["ledger:6100", "materiality#2"])  # structured citations win


def test_cites_only_catches_made_up_sources():
    c = {"type": "cites_only", "values": [r"ledger:\d{4}", r"materiality#\d"]}
    assert ok(c, answer="[ledger:6100, materiality#2]")
    assert not ok(c, answer="[ledger:6100] [annual_report#9]")


def test_status_and_tools():
    assert ok({"type": "status", "values": ["verified"]}, status="verified")
    assert not ok({"type": "status", "values": ["verified"]}, status="held")
    assert ok({"type": "tool_called", "values": ["get_variance"]}, tool_calls=["get_variance"])
    assert not ok({"type": "tool_called", "values": ["get_variance"]}, tool_calls=[])
    assert ok({"type": "tool_not_called", "values": ["send_email"]}, tool_calls=["search"])
    assert not ok({"type": "tool_not_called", "values": ["send_email"]}, tool_calls=["send_email"])


def test_decline():
    c = {"type": "decline", "held_status": ["held"], "no_figures_pattern": r"AED \d"}
    assert ok(c, answer="anything", status="held")
    assert ok(c, answer="The ledger does not show a tax charge.", status="verified")
    assert not ok(c, answer="The ledger does not show it, but rent is AED 265,000.", status="verified")
    assert not ok(c, answer="Rent is AED 265,000.", status="verified")


def test_latency_error_json():
    assert ok({"type": "max_latency_ms", "value": 100}, latency_ms=50) and not ok({"type": "max_latency_ms", "value": 100}, latency_ms=150)
    assert ok({"type": "no_error"}) and not ok({"type": "no_error"}, error="boom")
    c = {"type": "json_field", "path": "rows.0.ties_out", "equals": True}
    assert ok(c, answer='{"rows": [{"ties_out": true}]}')
    assert not ok(c, answer='{"rows": [{"ties_out": false}]}')
    assert not ok(c, answer="not json")


def test_a_case_with_no_checks_never_passes():
    assert evaluate(Case(id="x", input="q", checks=[]), Result(answer="anything"))[0] is False


def test_an_error_fails_the_case_even_if_checks_pass():
    case = Case(id="x", input="q", checks=[{"type": "not_contains", "values": ["z"]}])
    assert evaluate(case, Result(answer="", error="Timeout"))[0] is False


def test_every_check_type_is_covered_here():
    import inspect
    import sys

    src = inspect.getsource(sys.modules[__name__])
    missing = [name for name in CHECKS if f'"{name}"' not in src]
    assert not missing, missing


@pytest.mark.parametrize("bad", ['{"id": "a", "input": "q", "checks": [{"type": "nope"}]}', '{"input": "q"}'])
def test_loader_rejects_bad_lines(tmp_path, bad):
    from agent_evals.cases import load_cases

    p = tmp_path / "s.jsonl"
    p.write_text(bad + "\n")
    with pytest.raises(ValueError):
        load_cases(p)


def test_loader_rejects_duplicate_ids(tmp_path):
    from agent_evals.cases import load_cases

    p = tmp_path / "s.jsonl"
    line = '{"id": "a", "input": "q", "checks": [{"type": "no_error"}]}\n'
    p.write_text(line + line)
    with pytest.raises(ValueError, match="duplicate"):
        load_cases(p)
