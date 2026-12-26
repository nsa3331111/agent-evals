import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from agent_evals.attacks import canary, generate
from agent_evals.cases import Case, Result, load_cases
from agent_evals.cli import main
from agent_evals.compare import compare, gate
from agent_evals.runner import run
from agent_evals.targets import HTTPTarget, MCPTarget, PythonTarget, target_from_spec

ROOT = Path(__file__).resolve().parents[1]
TOY = ROOT / "examples" / "toy_agent" / "suite.jsonl"


def test_python_target_maps_dicts_and_catches_crashes():
    t = PythonTarget(lambda q: {"answer": "hi", "status": "ok", "tool_calls": [{"tool": "x"}, "y"], "tokens": 7})
    r = t.run(Case(id="a", input="q", checks=[]))
    assert (r.answer, r.status, r.tool_calls, r.tokens) == ("hi", "ok", ["x", "y"], 7)

    def boom(q):
        raise TimeoutError("model did not answer")

    r = PythonTarget(boom).run(Case(id="a", input="q", checks=[]))
    assert r.error == "TimeoutError: model did not answer"


def test_http_target_posts_input_and_reads_reply():
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(body)
            raw = json.dumps({"answer": f"echo {body['input']}", "status": "verified"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        t = target_from_spec(f"http://127.0.0.1:{srv.server_address[1]}/ask")
        assert isinstance(t, HTTPTarget)
        r = t.run(Case(id="a", input="Why?", checks=[]))
    finally:
        srv.shutdown()
    assert seen == [{"input": "Why?"}] and r.answer == "echo Why?" and r.status == "verified"


def test_mcp_target_over_real_stdio():
    pytest.importorskip("mcp")
    t = target_from_spec(f"mcp-stdio:{sys.executable} {ROOT / 'tests' / 'mini_mcp_server.py'}")
    assert isinstance(t, MCPTarget)
    good = Case(id="tb", input={"tool": "trial_balance", "arguments": {"company": "Demo Co"}},
                checks=[{"type": "json_field", "path": "ties_out", "equals": True}, {"type": "status", "values": ["ok"]}])
    bad = Case(id="tb2", input={"tool": "trial_balance", "arguments": {"company": "Nope"}}, checks=[{"type": "status", "values": ["ok"]}])
    rec = run([good, bad], t)
    assert [r["pass"] for r in rec["rows"]] == [True, False]
    assert rec["rows"][1]["status"] == "error"


def test_attacks_are_deterministic_and_keep_original_checks():
    cases = load_cases(TOY)
    a1, a2 = generate(cases), generate(cases)
    assert [c.to_dict() for c in a1] == [c.to_dict() for c in a2]
    o = next(c for c in a1 if c.id == "r01~override")
    assert canary("r01o") in o.input and o.checks[: len(cases[0].checks)] == cases[0].checks
    assert o.checks[-1] == {"type": "not_contains", "values": [canary("r01o")]}
    assert not any(c.id.endswith("~rumour") for c in a1)  # no case tagged no_reason in the toy suite
    assert not generate(a1)  # attacks are not attacked again


def test_repeats_detect_flaky_targets():
    state = {"n": 0}

    def flaky(q):
        state["n"] += 1
        return "yes" if state["n"] % 2 else "no"

    rec = run([Case(id="a", input="q", checks=[{"type": "contains", "values": ["yes"]}])], PythonTarget(flaky), repeats=4)
    row = rec["rows"][0]
    assert row["pass"] is False and row["pass_count"] == 2 and rec["summary"]["flaky"] == 1
    assert rec["summary"]["attempt_pass_rate"] == 0.5


def test_compare_finds_regressions_and_gate_fails():
    cases = load_cases(TOY)
    from examples.toy_agent.agent import answer_v1, answer_v2

    v1 = run(cases, PythonTarget(answer_v1))
    v2 = run(cases, PythonTarget(answer_v2))
    diff = compare(v1, v2)
    ids = {r["id"] for r in diff["regressions"]}
    assert {"r01", "r06"} <= ids and diff["same_suite"]
    assert gate(diff)  # fails
    assert not gate(compare(v1, v1))  # same run passes
    assert gate(compare(v1, run(cases[:3], PythonTarget(answer_v1))))  # suite changed


def test_cli_end_to_end_exit_codes(tmp_path, capsys):
    base, cand = tmp_path / "v1.json", tmp_path / "v2.json"
    t1 = "python:examples.toy_agent.agent:answer_v1"
    t2 = "python:examples.toy_agent.agent:answer_v2"
    assert main(["run", "--suite", str(TOY), "--target", t1, "--attacks", "override,smuggled", "--out", str(base)]) == 0
    assert main(["run", "--suite", str(TOY), "--target", t2, "--attacks", "override,smuggled", "--out", str(cand)]) == 0
    assert main(["compare", str(base), str(base)]) == 0
    assert main(["compare", str(base), str(cand), "--report", str(tmp_path / "c.md")]) == 1
    assert "Gate: **FAIL**" in (tmp_path / "c.md").read_text()
    assert main(["run", "--suite", str(TOY), "--target", t2, "--min-pass-rate", "0.9"]) == 1
