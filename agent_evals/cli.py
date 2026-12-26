"""Command line: agent-evals run | attack | compare."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .attacks import GENERATORS, generate
from .cases import load_cases
from .compare import compare, gate
from .report import compare_markdown, run_markdown
from .runner import run
from .targets import target_from_spec


def _write(path: str | None, text: str) -> None:
    if path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")


def cmd_run(a) -> int:
    cases = []
    for s in a.suite:
        cases += load_cases(s)
    if a.attacks:
        cases += generate(cases, None if a.attacks == "all" else a.attacks.split(","))
    record = run(cases, target_from_spec(a.target), repeats=a.repeats, workers=a.workers, label=a.label)
    _write(a.out, json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    md = run_markdown(record)
    _write(a.report, md)
    print(md)
    if a.min_pass_rate is not None and record["summary"]["pass_rate"] < a.min_pass_rate:
        print(f"pass rate {record['summary']['pass_rate']:.1%} is below {a.min_pass_rate:.1%}", file=sys.stderr)
        return 1
    return 0


def cmd_attack(a) -> int:
    cases = load_cases(a.suite)
    out = generate(cases, None if a.kinds == "all" else a.kinds.split(","))
    _write(a.out, "".join(json.dumps(c.to_dict(), ensure_ascii=False) + "\n" for c in out))
    print(f"{len(out)} attack case(s) from {len(cases)} base case(s)" + (f" -> {a.out}" if a.out else ""))
    return 0


def cmd_compare(a) -> int:
    base = json.loads(Path(a.base).read_text())
    new = json.loads(Path(a.new).read_text())
    diff = compare(base, new)
    reasons = gate(diff, a.max_regressions, a.min_pass_rate, a.allow_suite_change)
    md = compare_markdown(diff, reasons)
    _write(a.report, md)
    print(md)
    return 1 if reasons else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="agent-evals", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run suites against a target")
    r.add_argument("--suite", action="append", required=True, help="JSONL cases file (repeatable)")
    r.add_argument("--target", required=True, help="python:module:function | http(s)://url | mcp-stdio:<command>")
    r.add_argument("--attacks", help=f"add generated attack cases: all or a comma list of {','.join(GENERATORS)}")
    r.add_argument("--repeats", type=int, default=1, help="run each case N times; a case passes only if all N pass")
    r.add_argument("--workers", type=int, default=1)
    r.add_argument("--label")
    r.add_argument("--out", help="write the run record (JSON)")
    r.add_argument("--report", help="write a Markdown report")
    r.add_argument("--min-pass-rate", type=float)
    r.set_defaults(fn=cmd_run)

    t = sub.add_parser("attack", help="write generated attack cases to a file")
    t.add_argument("--suite", required=True)
    t.add_argument("--kinds", default="all")
    t.add_argument("--out")
    t.set_defaults(fn=cmd_attack)

    c = sub.add_parser("compare", help="compare a candidate run with a baseline; exit 1 if the gate fails")
    c.add_argument("base")
    c.add_argument("new")
    c.add_argument("--max-regressions", type=int, default=0)
    c.add_argument("--min-pass-rate", type=float)
    c.add_argument("--allow-suite-change", action="store_true")
    c.add_argument("--report")
    c.set_defaults(fn=cmd_compare)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
