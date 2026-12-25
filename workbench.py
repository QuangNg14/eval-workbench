"""Blind review packets, a regression gate for CI, and agreement between reviewers."""

import argparse
import json
import re
import sys
from pathlib import Path

from agreement import agreement_text
from cases import CaseSet, load_cases, role_words
from eval_core import (
    FIXTURE, ROOT, Packet, Result, adjudicate, assignment, ballot, make_key, metrics, read_object,
)
from gate import compare, gate_text
from presentation import report_html, report_text, review_html

RUNS = ROOT / "runs"

# Windows opens a device, not a directory, for these names in any folder.
WINDOWS_DEVICE = re.compile(r"(?i)con|prn|aux|nul|com[1-9]|lpt[1-9]")


def run_path(name: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name) or WINDOWS_DEVICE.fullmatch(name):
        raise ValueError("Use a simple run name (letters, numbers, hyphens or underscores).")
    return RUNS / name


def write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def prepare(run: Path, cases: CaseSet, demo: bool) -> None:
    key = make_key(demo, cases.sha256)
    packet = assignment(cases.data, key)
    if run.exists():
        raise ValueError(f"Run already exists: {run.name}. Use a fresh name.")
    run.mkdir(parents=True)
    reviewer = run / "reviewer"
    reviewer.mkdir()
    if cases.text is not None:
        (run / "cases.json").write_bytes(cases.text.encode("utf-8"))
        if named := role_words(cases.data):
            sys.stderr.write('Warning: the reviewer will see the word "baseline" or "candidate" in these cases, '
                             f"which can break the blinding: {', '.join(named)}\n")
    write_json(run / "key.json", key)
    write_json(reviewer / "ballot.json", ballot(cases.data, packet))
    (reviewer / "review.html").write_text(review_html(cases.data, packet), encoding="utf-8")
    sys.stdout.write(f"Review page and companion ballot: {reviewer}\n")


def load_run(run: Path) -> tuple[dict, Packet]:
    """The exact cases this run was prepared with, or an error if they changed since."""
    key, copy = read_object(run / "key.json"), run / "cases.json"
    cases = load_cases(copy if copy.exists() else None)
    if key.get("dataset_sha256") != cases.sha256:
        raise ValueError(f"The cases for {run.name} changed after it was prepared (SHA-256 mismatch). Not scored.")
    return cases.data, assignment(cases.data, key)


def results(run: Path) -> tuple[Packet, list[Result], dict[str, dict[str, str]]]:
    data, packet = load_run(run)
    rows = adjudicate(data, packet, read_object(run / "reviewer" / "ballot.json"))
    return packet, rows, metrics(data, rows)


def score(run: Path) -> None:
    path = run / "report.html"
    if path.exists():
        raise ValueError(f"Run already revealed: {path}. Start a new run for another review.")
    packet, rows, groups = results(run)
    html = report_html(packet, rows, groups)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(html)
    sys.stdout.write(report_text(packet, rows, groups) + f"\nReport: {path}\n")


def agree(runs: list[Path]) -> None:
    if len(runs) < 2 or len(set(runs)) < len(runs):
        raise ValueError("Name at least two different runs.")
    for run in runs:
        if not (run / "report.html").is_file():
            raise ValueError(f"{run.name} is not revealed. Score it first; an open ballot stays blind.")
    reviews, datasets = {}, set()
    for run in runs:
        packet, rows, groups = results(run)
        if packet.mode == "demo":
            raise ValueError(f"{run.name} is a scripted demo, not a reviewer.")
        # Rebuilding the report also catches a ballot edited after the reveal. Words only: Windows writes CRLF.
        saved = (run / "report.html").read_text(encoding="utf-8")
        if report_html(packet, rows, groups).split() != saved.split():
            raise ValueError(f"{run.name}: the ballot does not match its revealed report.")
        reviews[run.name] = rows
        datasets.add(packet.dataset)
    if len(datasets) > 1:
        raise ValueError("These runs judged different cases, so their votes cannot be compared.")
    sys.stdout.write(agreement_text(reviews) + "\n")


def check(args: argparse.Namespace) -> int:
    cases = load_cases(args.cases)
    result = compare(cases, args.max_regressions, args.min_pass_rate)
    if args.json:
        if args.json.exists() and args.json.samefile(args.cases or FIXTURE):
            raise ValueError("--json would overwrite the cases file.")
        write_json(args.json, result)
    sys.stdout.write(gate_text(result) + "\n")
    return 1 if result["reasons"] else 0


def count(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,6}", value):
        raise argparse.ArgumentTypeError("expected a whole number, 0 or more")
    return int(value)


def share(value: str) -> float:
    if not re.fullmatch(r"0|1|[01]?\.[0-9]+", value) or float(value) > 1:
        raise argparse.ArgumentTypeError("expected a share between 0 and 1, such as 0.9")
    return float(value)


def arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare the saved outputs of a baseline and a candidate.")
    sub = parser.add_subparsers(dest="action", required=True)
    for name, help_text in (
        ("prepare", "Create a fresh blind packet and blank manual ballot"),
        ("score", "Validate the completed ballot, reveal roles and save the report once"),
        ("demo", "Generate and score a repeatable, explicitly scripted example"),
    ):
        command = sub.add_parser(name, help=help_text)
        command.add_argument("run", help="Name under the ignored runs directory")
        if name != "score":
            command.add_argument("--cases", type=Path, metavar="FILE", help="Your cases; default: built-in fixture")
    gate = sub.add_parser("check", help="Regression gate for CI: exit 0 pass, 1 regression, 2 bad input")
    gate.add_argument("--cases", type=Path, metavar="FILE", help="Your cases; default: built-in fixture")
    gate.add_argument("--max-regressions", type=count, default=0, metavar="N", help="Allowed regressions (default 0)")
    gate.add_argument("--min-pass-rate", type=share, metavar="X", help="Lowest candidate pass rate, 0 to 1")
    gate.add_argument("--json", type=Path, metavar="FILE", help="Also write the result as JSON")
    pair = sub.add_parser("agree", help="Compare the votes of two or more revealed runs over the same cases")
    pair.add_argument("runs", nargs="+", metavar="run")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = arguments().parse_args(argv)
    try:
        if args.action == "check":
            return check(args)
        if args.action == "agree":
            agree([run_path(name) for name in args.runs])
            return 0
        run = run_path(args.run)
        if args.action != "score":
            demo = args.action == "demo"
            prepare(run, load_cases(args.cases, demo), demo)
        if args.action != "prepare":
            score(run)
    except (ValueError, OSError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 2 if args.action == "check" else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
