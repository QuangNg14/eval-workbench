"""Load a cases file: the pinned fixture by default, or your own. Errors name the case and the field."""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from eval_core import CHOICES, PIN, ROLES, digest, frozen, parse_object

MAX_BYTES, MAX_CASES, MAX_TESTS, MAX_TEXT, MAX_DEPTH = 5_000_000, 500, 100, 50_000, 20
CASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
RULE_ID = re.compile(r"[^\[\]\s](?:[^\[\]\r\n]{0,62}[^\[\]\s])?")  # must be able to appear as [ID]
DISPOSITIONS = ("answer", "defer")


@dataclass(frozen=True)
class CaseSet:
    data: dict
    sha256: str
    text: str | None = None  # None for the built-in fixture, which needs no copy in the run


def need(ok: bool, where: str, problem: str) -> None:
    if not ok:
        raise ValueError(f"{where}: {problem}")


def fields(value: object, where: str, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> None:
    need(isinstance(value, dict), where, "expected an object")
    for name in required:
        need(name in value, where, f"missing field {json.dumps(name)}")
    for name in value:
        need(name in required + optional, where, f"unknown field {json.dumps(name)}")


def text(value: object, where: str, limit: int = MAX_TEXT, empty: bool = False) -> None:
    need(isinstance(value, str), where, "expected a string")
    need(empty or bool(value.strip()), where, "must not be blank")
    need(len(value) <= limit, where, f"longer than {limit} characters")
    need(not re.search("[\ud800-\udfff]", value), where, "contains half of a Unicode surrogate pair")


def one_of(value: object, where: str, allowed: tuple[str, ...]) -> None:
    need(isinstance(value, str) and value in allowed, where, f"expected one of: {', '.join(allowed)}")


def recorded(value: object, where: str, depth: int = 0) -> None:
    """Any JSON value that a browser can parse and both views can show."""
    need(depth <= MAX_DEPTH, where, f"nested more than {MAX_DEPTH} levels")
    if isinstance(value, str):
        text(value, where, empty=True)
    elif isinstance(value, float):
        need(math.isfinite(value), where, "expected a finite number")
    elif isinstance(value, (list, dict)):
        for item in [*value, *value.values()] if isinstance(value, dict) else value:
            recorded(item, where, depth + 1)


def policy_case(case: dict, where: str, rules: dict) -> None:
    expected = case["expected"]
    fields(expected, f"{where}, expected", ("disposition", "decision", "citations"))
    one_of(expected["disposition"], f"{where}, expected.disposition", DISPOSITIONS)
    text(expected["decision"], f"{where}, expected.decision")
    cited, at = expected["citations"], f"{where}, expected.citations"
    need(isinstance(cited, list) and all(isinstance(c, str) for c in cited), at, "expected a list of rule IDs")
    need(len(set(cited)) == len(cited), at, "lists a rule ID twice")
    for ref in cited:
        need(ref in rules, at, f"{json.dumps(ref)} is not a rule in policy")
    for role in ROLES:
        text(case["outputs"][role]["decision"], f"{where}, outputs.{role}.decision", empty=True)


def coding_case(case: dict, where: str) -> None:
    tests = case["tests"]
    need(isinstance(tests, dict) and 0 < len(tests) <= MAX_TESTS, f"{where}, tests",
         f"expected an object with 1 to {MAX_TESTS} named tests")
    for name, test in tests.items():
        at = f"{where}, tests.{json.dumps(name)}"
        text(name, at, 200)
        fields(test, at, ("input", "want"))
        recorded(test["input"], f"{at}.input")
        recorded(test["want"], f"{at}.want")
    for role in ROLES:
        observed, at = case["outputs"][role]["observed"], f"{where}, outputs.{role}.observed"
        fields(observed, at, tuple(tests))
        for name, value in observed.items():
            recorded(value, f"{at}.{json.dumps(name)}")


def check_case(case: object, where: str, rules: dict, demo: bool) -> None:
    need(isinstance(case, dict), where, "expected an object")
    need("kind" in case, where, 'missing field "kind"')
    one_of(case["kind"], f"{where}, kind", ("policy", "coding"))
    policy = case["kind"] == "policy"
    votes = ("demo_vote",)
    fields(case, where, ("id", "kind", "prompt", "expected" if policy else "tests", "outputs")
           + (votes if demo else ()), votes)
    text(case["prompt"], f"{where}, prompt")
    fields(case["outputs"], f"{where}, outputs", ROLES)
    for role in ROLES:
        out, at = case["outputs"][role], f"{where}, outputs.{role}"
        fields(out, at, ("text", "disposition", "decision" if policy else "observed"))
        text(out["text"], f"{at}.text", empty=True)  # an empty response is a real, bad output
        one_of(out["disposition"], f"{at}.disposition", DISPOSITIONS)
    if policy:
        policy_case(case, where, rules)
    else:
        coding_case(case, where)
    if "demo_vote" in case:
        fields(case["demo_vote"], f"{where}, demo_vote", ("prefer", "reason"))
        one_of(case["demo_vote"]["prefer"], f"{where}, demo_vote.prefer", ROLES + CHOICES[2:])
        text(case["demo_vote"]["reason"], f"{where}, demo_vote.reason")


def validate(data: dict, demo: bool = False) -> None:
    fields(data, "cases file", ("edition", "cases"), ("policy",))
    text(data["edition"], "edition", 200)
    rules = data.setdefault("policy", {})  # optional; every view expects the key
    need(isinstance(rules, dict), "policy", "expected an object of rule IDs and rule text")
    for ref, rule in rules.items():
        need(bool(RULE_ID.fullmatch(ref)), f"policy, {json.dumps(ref)}",
             "use a rule ID of 1 to 64 characters without square brackets")
        text(ref, f"policy, {json.dumps(ref)}")
        text(rule, f"policy, {json.dumps(ref)}")
    cases = data["cases"]
    need(isinstance(cases, list) and 0 < len(cases) <= MAX_CASES, "cases",
         f"expected a list of 1 to {MAX_CASES} cases")
    seen, problems = set(), []
    for n, case in enumerate(cases, 1):
        try:
            i = case.get("id") if isinstance(case, dict) else None
            need(isinstance(i, str) and bool(CASE_ID.fullmatch(i)), f"case {n}, id",
                 "use 1 to 64 letters, numbers, dots, hyphens or underscores")
            need(i not in seen, f"case {n}, id", f"{i} is already used by an earlier case")
            seen.add(i)
            check_case(case, f"case {n} ({i})", rules, demo)
        except ValueError as exc:
            problems.append(str(exc))
    if problems:
        more = [f"and {len(problems) - 20} more cases with problems"] if len(problems) > 20 else []
        raise ValueError("\n  ".join(["The cases file is not valid.", *problems[:20], *more]))


def load_cases(path: Path | None = None, demo: bool = False) -> CaseSet:
    if path is None:
        return CaseSet(frozen(), PIN)
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    need(len(raw) <= MAX_BYTES, path.name, f"larger than {MAX_BYTES} bytes")
    try:
        content = raw.replace(b"\r\n", b"\n").decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"{path.name} is not UTF-8 text.") from None
    data = parse_object(content, path.name)
    validate(data, demo)
    return CaseSet(data, digest(content), content)


def role_words(data: dict) -> list[str]:
    """Cases whose visible text names a role. The warning must not say which response it is in."""
    def shown(case: dict) -> str:
        outputs = [(out["text"], out.get("observed")) for out in case["outputs"].values()]
        return json.dumps([case["id"], case["prompt"], case.get("tests"), outputs])
    return [c["id"] for c in data["cases"] if re.search(r"(?i)baseline|candidate", shown(c))]
