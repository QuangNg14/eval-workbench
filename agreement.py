"""Agreement between reviewers who judged the same cases under different blinding."""

from collections import Counter
from itertools import combinations

from eval_core import Result, ratio
from presentation import literal

PREFERRED = {"win": "candidate", "regression": "baseline", "tie": "tie", "abstain": "abstain"}


def kappa(first: list[str], second: list[str]) -> float | None:
    """Cohen's kappa, or None when chance alone already predicts full agreement."""
    n = len(first)
    agreed = sum(a == b for a, b in zip(first, second, strict=True))
    left, right = Counter(first), Counter(second)
    chance = sum(count * right[label] for label, count in left.items())  # expected agreement times n * n
    return None if chance == n * n else (n * agreed - chance) / (n * n - chance)


def agreement_text(reviews: dict[str, list[Result]]) -> str:
    lines = ["Votes mapped back to baseline, candidate, tie or abstain. Abstain counts as a fourth answer.",
             "With few cases kappa moves a lot on one vote; read the disagreements first."]
    for (name_a, rows_a), (name_b, rows_b) in combinations(reviews.items(), 2):
        votes_a, votes_b = ([PREFERRED[r.preference] for r in rows] for rows in (rows_a, rows_b))
        differ = [(a, b) for a, b in zip(rows_a, rows_b) if a.preference != b.preference]
        value = kappa(votes_a, votes_b)
        shown = f"{value:.2f}" if value is not None else (
            "undefined, expected agreement is 1 (both gave every case the same single answer)")
        lines += [f"\n{name_a} and {name_b}",
                  f"  Raw agreement: {ratio(len(rows_a) - len(differ), len(rows_a))}",
                  f"  Cohen's kappa: {shown}", f"  Disagreements: {len(differ)}"]
        for a, b in differ:
            lines.append(f"    {a.id}")
            lines += [f"      {name}: {PREFERRED[r.preference]}, {literal(r.reason)}"
                      for name, r in ((name_a, a), (name_b, b))]
    return "\n".join(lines)
