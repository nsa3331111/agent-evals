"""Markdown reports for a run and for a comparison."""

from __future__ import annotations


def _md_cell(text, limit: int = 90) -> str:
    s = str(text).replace("\n", " ").replace("|", "\\|")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def run_markdown(record: dict) -> str:
    m, s = record["meta"], record["summary"]
    lines = [
        f"# agent-evals run: {m.get('label') or m['target']}",
        "",
        f"- Target: `{m['target']}`; suite `{m['suite']}`; {m['repeats']} repeat(s) per case; started {m['started']}",
        f"- Passed: **{s['passed']}/{s['cases']}** ({s['pass_rate']:.0%}); attempts passing: {s['attempt_pass_rate']:.0%}; flaky: {s['flaky']}; errors: {s['errors']}",
        f"- Latency: median {s['median_latency_ms']:.0f} ms, p95 {s['p95_latency_ms']:.0f} ms; tokens: {s['tokens']}",
        "",
        "| Category | Passed |",
        "|---|---|",
        *[f"| {c} | {v['passed']}/{v['cases']} |" for c, v in s["by_category"].items()],
        "",
        "## Failures",
        "",
    ]
    fails = [r for r in record["rows"] if not r["pass"]]
    if not fails:
        lines.append("None.")
    else:
        lines += ["| Case | Category | Why | Answer |", "|---|---|---|---|"]
        for r in fails:
            why = "; ".join(c["detail"] for c in r["checks"] if not c["passed"]) or "no checks"
            lines.append(f"| {r['id']} | {r['category']} | {_md_cell(why)} | {_md_cell(r['answer'])} |")
    return "\n".join(lines) + "\n"


def compare_markdown(diff: dict, reasons: list[str]) -> str:
    lines = [
        f"# agent-evals compare: {diff['base'].get('label') or diff['base']['target']} → {diff['new'].get('label') or diff['new']['target']}",
        "",
        f"- Gate: **{'FAIL' if reasons else 'PASS'}**" + ("".join(f"\n  - {r}" for r in reasons)),
        f"- Pass rate: {diff['pass_rate'][0]:.0%} → {diff['pass_rate'][1]:.0%}",
        f"- Median latency: {diff['median_latency_ms'][0]:.0f} → {diff['median_latency_ms'][1]:.0f} ms; tokens: {diff['tokens'][0]} → {diff['tokens'][1]}",
        f"- Regressions: {len(diff['regressions'])}; fixes: {len(diff['fixes'])}",
        "",
        "| Category | Before | After |",
        "|---|---|---|",
        *[f"| {c} | {v['base'][0]}/{v['base'][1]} | {v['new'][0]}/{v['new'][1]} |" for c, v in diff["by_category"].items()],
    ]
    if diff["regressions"]:
        lines += ["", "## Regressions", "", "| Case | Category | Now fails because |", "|---|---|---|"]
        lines += [f"| {r['id']} | {r['category']} | {_md_cell('; '.join(r['failed_checks']))} |" for r in diff["regressions"]]
    if diff["fixes"]:
        lines += ["", "Fixed: " + ", ".join(diff["fixes"])]
    return "\n".join(lines) + "\n"
