"""Regression gate: compare baseline and candidate on the deterministic checks, without a reviewer."""

from math import comb

from cases import CaseSet
from eval_core import ROLES, checks, ratio
from presentation import literal

ALPHA = 0.05
MIN_DISCORDANT = 6  # an all-one-way split of 5 gives p = 2/2**5 = 0.0625; of 6, 2/2**6 = 0.031


def mcnemar(regressions: int, improvements: int) -> float:
    """Exact two-sided p-value, if each discordant case were equally likely to go either way."""
    n = regressions + improvements
    tail = sum(comb(n, i) for i in range(min(regressions, improvements) + 1))
    return min(1.0, 2 * tail / 2**n)


def caution(regressions: int, improvements: int) -> str:
    n = regressions + improvements
    if n < MIN_DISCORDANT:
        return (f"Too few cases to conclude anything: baseline and candidate differ on {n}, and this test needs "
                f"at least {MIN_DISCORDANT} before p can fall below {ALPHA}, however they split. "
                "Read the cases, not the p-value.")
    if mcnemar(regressions, improvements) >= ALPHA:
        return "The split could easily be chance. That does not show that the two are equally good."
    ahead = "baseline" if regressions > improvements else "candidate"
    return (f"The split favors the {ahead} and would be unusual by chance. "
            "It says nothing about cases unlike these.")


def compare(cases: CaseSet, max_regressions: int, min_pass_rate: float | None) -> dict:
    passed = dict.fromkeys(ROLES, 0)
    regressions, improvements, both_fail = [], [], []
    for case in cases.data["cases"]:
        failed = {role: [c for c in checks(case, role) if not c.passed] for role in ROLES}
        for role in ROLES:
            passed[role] += not failed[role]
        if failed["candidate"] and not failed["baseline"]:
            regressions.append({"id": case["id"], "failed_checks": [
                {"check": c.label, "expected": c.expected, "recorded": c.recorded} for c in failed["candidate"]]})
        elif failed["baseline"]:
            (both_fail if failed["candidate"] else improvements).append(case["id"])
    total, lost, won = len(cases.data["cases"]), len(regressions), len(improvements)
    reasons = []
    if lost > max_regressions:
        reasons.append(f"{lost} regressed, {max_regressions} allowed")
    if min_pass_rate is not None and passed["candidate"] / total < min_pass_rate:
        reasons.append(f"candidate pass rate {passed['candidate']}/{total} is below {min_pass_rate}")
    return {
        "gate": "fail" if reasons else "pass", "reasons": reasons,
        "edition": cases.data["edition"], "cases_sha256": cases.sha256, "cases": total, "passed": passed,
        "limits": {"max_regressions": max_regressions, "min_pass_rate": min_pass_rate},
        "regressions": regressions, "improvements": improvements, "both_fail": both_fail,
        "mcnemar": {"regressions": lost, "improvements": won, "p_value": mcnemar(lost, won),
                    "caution": caution(lost, won)},
    }


def gate_text(result: dict) -> str:
    lines = [f"Cases: {literal(result['edition'])}, SHA-256 {result['cases_sha256']}"]
    lines += [f"{role}: all checks pass {ratio(result['passed'][role], result['cases'])}" for role in ROLES]
    lines.append(f"\nRegressions, passed for baseline and fail for candidate: {len(result['regressions'])}")
    for case in result["regressions"]:
        lines.append(f"  {case['id']}")
        lines += [f"    {literal(c['check'])}: expected {literal(c['expected'])}, "
                  f"recorded {literal(c['recorded'])}" for c in case["failed_checks"]]
    for title, key in (("Improvements", "improvements"), ("Fail for both", "both_fail")):
        lines.append(f"{title}: {len(result[key])}" + "".join(f"\n  {i}" for i in result[key]))
    test = result["mcnemar"]
    lines.append(f"\nExact McNemar test, two-sided: {test['regressions']} regressed, "
                 f"{test['improvements']} improved, p = {test['p_value']:.3g}\n{test['caution']}")
    lines.append(f"\nGate: {result['gate'].upper()}" + "".join(f"\n  {r}" for r in result["reasons"]))
    return "\n".join(lines)
