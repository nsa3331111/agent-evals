"""Compare two run records (a baseline and a candidate) and decide whether the candidate may ship."""

from __future__ import annotations


def compare(base: dict, new: dict) -> dict:
    b = {r["id"]: r for r in base["rows"]}
    n = {r["id"]: r for r in new["rows"]}
    shared = sorted(set(b) & set(n))
    regressions = [i for i in shared if b[i]["pass"] and not n[i]["pass"]]
    fixes = [i for i in shared if not b[i]["pass"] and n[i]["pass"]]
    cats = sorted(set(base["summary"]["by_category"]) | set(new["summary"]["by_category"]))
    by_cat = {}
    for c in cats:
        bc = base["summary"]["by_category"].get(c, {"passed": 0, "cases": 0})
        nc = new["summary"]["by_category"].get(c, {"passed": 0, "cases": 0})
        by_cat[c] = {"base": [bc["passed"], bc["cases"]], "new": [nc["passed"], nc["cases"]]}
    return {
        "base": base["meta"],
        "new": new["meta"],
        "same_suite": base["meta"].get("suite") == new["meta"].get("suite"),
        "regressions": [{"id": i, "category": n[i]["category"], "failed_checks": [c["detail"] for c in n[i]["checks"] if not c["passed"]]} for i in regressions],
        "fixes": fixes,
        "only_in_base": sorted(set(b) - set(n)),
        "only_in_new": sorted(set(n) - set(b)),
        "pass_rate": [base["summary"]["pass_rate"], new["summary"]["pass_rate"]],
        "median_latency_ms": [base["summary"]["median_latency_ms"], new["summary"]["median_latency_ms"]],
        "tokens": [base["summary"]["tokens"], new["summary"]["tokens"]],
        "by_category": by_cat,
    }


def gate(diff: dict, max_regressions: int = 0, min_pass_rate: float | None = None, allow_suite_change: bool = False) -> list[str]:
    """Reasons the candidate fails the gate; empty means it passes."""
    reasons = []
    if not diff["same_suite"] and not allow_suite_change:
        reasons.append("the two runs used different suites; rerun the baseline or pass --allow-suite-change")
    if len(diff["regressions"]) > max_regressions:
        reasons.append(f"{len(diff['regressions'])} case(s) that passed before now fail (limit {max_regressions})")
    if min_pass_rate is not None and diff["pass_rate"][1] < min_pass_rate:
        reasons.append(f"pass rate {diff['pass_rate'][1]:.1%} is below {min_pass_rate:.1%}")
    return reasons
