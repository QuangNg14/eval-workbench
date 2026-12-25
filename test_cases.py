import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cases
import workbench
from browser_review import Review
from eval_core import PIN, ROLES, assignment, digest, frozen, make_key, read_object
from test_browser_review import request, running

HOSTILE = ("</pre></h2></div><script>alert(\"x\")</script><img src=x onerror='alert(1)'>&amp; "
           "\u202e \u6f22\u5b57 \U0001f642")
BASE = {
    "edition": "Test cases",
    "policy": {"R-1": "Shut the gate."},
    "cases": [
        {"id": "gate", "kind": "policy", "prompt": "Open or shut?",
         "expected": {"disposition": "answer", "decision": "shut", "citations": ["R-1"]},
         "outputs": {"baseline": {"text": "Shut it [R-1].", "disposition": "answer", "decision": "shut"},
                     "candidate": {"text": "Leave it.", "disposition": "answer", "decision": "open"}}},
        {"id": "sum", "kind": "coding", "prompt": "Add the numbers.",
         "tests": {"pair": {"input": [1, 2], "want": 3}},
         "outputs": {"baseline": {"text": "three", "disposition": "answer", "observed": {"pair": 3}},
                     "candidate": {"text": "3", "disposition": "answer", "observed": {"pair": 3}}}},
    ],
}


class Tags(HTMLParser):
    """Element structure and visible text, as a browser would build them."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.tags: list[tuple] = []
        self.shown = ""
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self.tags.append((tag, attrs))

    def handle_data(self, data: str) -> None:
        self.shown += data


class CasesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "mine.json"
        self.data = deepcopy(BASE)

    def save(self, data: dict | None = None) -> Path:
        self.file.write_text(json.dumps(data or self.data), encoding="utf-8")
        return self.file

    def cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with patch.object(workbench, "RUNS", self.root / "runs"), redirect_stdout(out), redirect_stderr(err):
            code = workbench.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def vote_all(self, run: str, choice: str = "A", reason: str = "Clearer.") -> None:
        path = self.root / "runs" / run / "reviewer" / "ballot.json"
        submitted = read_object(path)
        for vote in submitted["votes"].values():
            vote.update(choice=choice, reason=reason)
        path.write_text(json.dumps(submitted), encoding="utf-8")


class ValidationTests(CasesTestCase):
    def rejected(self, message: str) -> None:
        with self.assertRaises(ValueError) as caught:
            cases.load_cases(self.save())
        self.assertIn(message, str(caught.exception))

    def test_errors_name_the_case_and_the_field(self) -> None:
        gate, total = "case 1 (gate)", "case 2 (sum)"
        for path, value, message in (
            (("cases", 1, "id"), "gate", "case 2, id: gate is already used by an earlier case"),
            (("cases", 0, "id"), "a b", "case 1, id: use 1 to 64"),
            (("cases", 0, "id"), 7, "case 1, id: use 1 to 64"),
            (("cases", 0), "gate", "case 1, id"),
            (("cases", 0, "kind"), "essay", f"{gate}, kind: expected one of: policy, coding"),
            (("cases", 0, "kind"), None, f"{gate}, kind: expected one of"),
            (("cases", 0, "prompt"), "  ", f"{gate}, prompt: must not be blank"),
            (("cases", 0, "prompt"), "x" * (cases.MAX_TEXT + 1), f"{gate}, prompt: longer than 50000"),
            (("cases", 0, "prompt"), "\ud800", f"{gate}, prompt: contains half of a Unicode"),
            (("cases", 0, "note"), "hi", f'{gate}: unknown field "note"'),
            (("cases", 0, "outputs"), {"baseline": {}}, f'{gate}, outputs: missing field "candidate"'),
            (("cases", 0, "outputs", "candidate"), [], f"{gate}, outputs.candidate: expected an object"),
            (("cases", 0, "outputs", "candidate", "text"), None, f"{gate}, outputs.candidate.text: expected a string"),
            (("cases", 0, "outputs", "baseline", "disposition"), "maybe", f"{gate}, outputs.baseline.disposition"),
            (("cases", 0, "outputs", "baseline", "decision"), 3, f"{gate}, outputs.baseline.decision: expected"),
            (("cases", 0, "expected", "citations"), "R-1", f"{gate}, expected.citations: expected a list"),
            (("cases", 0, "expected", "citations"), ["R-1", "R-1"], f"{gate}, expected.citations: lists a rule"),
            (("cases", 0, "expected", "citations"), ["R-9"], f'{gate}, expected.citations: "R-9" is not a rule'),
            (("cases", 0, "demo_vote"), {"prefer": "A", "reason": "x"}, f"{gate}, demo_vote.prefer"),
            (("cases", 1, "tests"), {}, f"{total}, tests: expected an object with 1 to 100"),
            (("cases", 1, "tests", "pair"), {"input": 1}, f'{total}, tests."pair": missing field "want"'),
            (("cases", 1, "tests", "zero"), {"input": [], "want": 0},
             f'{total}, outputs.baseline.observed: missing field "zero"'),
            (("cases", 1, "outputs", "candidate", "observed", "extra"), 1,
             f'{total}, outputs.candidate.observed: unknown field "extra"'),
            (("cases", 1, "outputs", "candidate", "observed", "pair"), float("nan"),
             f'{total}, outputs.candidate.observed."pair": expected a finite number'),
            (("cases",), [], "cases: expected a list of 1 to 500 cases"),
            (("cases",), {}, "cases: expected a list"),
            (("edition",), "", "edition: must not be blank"),
            (("policy",), [], "policy: expected an object"),
            (("policy", "R]"), "Text", 'policy, "R]": use a rule ID'),
        ):
            with self.subTest(path=path, message=message):
                self.data = deepcopy(BASE)
                *parents, last = path
                target = self.data
                for step in parents:
                    target = target[step]
                target[last] = value
                self.rejected(message)

    def test_every_bad_case_is_reported_in_one_run(self) -> None:
        self.data["cases"][0]["prompt"] = ""
        self.data["cases"][1]["kind"] = "essay"
        self.rejected("case 1 (gate), prompt: must not be blank\n  case 2 (sum), kind")

    def test_unreadable_files_are_refused(self) -> None:
        nested = json.dumps(BASE).replace('"want": 3', '"want": ' + "[" * 30 + "]" * 30)
        for raw, message in (
            (b"{", "mine.json is not valid JSON"),
            (b"[]", "Expected a JSON object in mine.json"),
            (b'{"edition": "a", "edition": "b"}', 'Duplicate JSON key in mine.json: "edition"'),
            (json.dumps(BASE).encode("utf-16"), "mine.json is not UTF-8 text"),
            (json.dumps(BASE).replace('"want": 3', '"want": 1e999').encode(), "expected a finite number"),
            (nested.encode(), "nested more than 20 levels"),
            (b'{"edition":' + b"[" * 200_000, "nested too deeply"),
            (b" " * (cases.MAX_BYTES + 1), "larger than 5000000 bytes"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.file.write_bytes(raw)
                cases.load_cases(self.file)

    def test_optional_parts_and_windows_files_are_accepted(self) -> None:
        del self.data["policy"]
        self.data["cases"][0]["expected"]["citations"] = []
        self.data["cases"][0]["outputs"]["candidate"]["text"] = ""
        plain = json.dumps(self.data, indent=1)
        self.file.write_bytes(plain.encode())
        loaded = cases.load_cases(self.file)
        self.assertEqual(loaded.data["policy"], {})
        self.file.write_bytes(b"\xef\xbb\xbf" + plain.replace("\n", "\r\n").encode())
        self.assertEqual(cases.load_cases(self.file), loaded)
        with self.assertRaisesRegex(ValueError, r'case 1 \(gate\): missing field "demo_vote"'):
            cases.load_cases(self.file, demo=True)

    def test_the_built_in_fixture_meets_the_same_rules(self) -> None:
        cases.validate(frozen(), demo=True)
        self.assertEqual(cases.load_cases().sha256, PIN)


class RunTests(CasesTestCase):
    def test_demo_output_is_the_published_one(self) -> None:
        code, out, _ = self.cli("demo", "sample")
        self.assertEqual(code, 0)
        run = self.root / "runs" / "sample"
        kept = "".join(line for line in out.splitlines(True) if not line.startswith(("Report: ", "Review page")))
        self.assertEqual(digest(kept), "f11249673de7f718d22e86a7132394bd2ec2b864f48bc07e224b04bd59487a2e")
        self.assertEqual({p.relative_to(run).as_posix(): digest(p.read_text(encoding="utf-8"))
                          for p in run.rglob("*") if p.is_file()}, {
            "key.json": "12e4eb2e26bcdbbe2d41e1733cdf0de493aa6448f2f152bde2066ef6304ef96d",
            "report.html": "eca7eea46e8c30b98b609fe615e1f5164bcc58331fee5271d1ea10f218f40f76",
            "reviewer/ballot.json": "ff30ccb3cb81423f2705bf12f02d723197a9900b114a30a8fa4157ae8de4936d",
            "reviewer/review.html": "f117e636e88a1805dc942e0fd907271d6ad265e6a11a4d33fc58b32dc56f9105",
        })

    def test_a_run_keeps_its_own_cases(self) -> None:
        self.assertEqual(self.cli("prepare", "mine", "--cases", str(self.save()))[0], 0)
        self.file.unlink()
        run = self.root / "runs" / "mine"
        self.assertEqual(read_object(run / "key.json")["dataset_sha256"], digest(json.dumps(BASE)))
        self.vote_all("mine")
        code, out, _ = self.cli("score", "mine")
        self.assertEqual(code, 0)
        self.assertIn("baseline: all checks pass / cases: 2/2 (100%)", out)
        self.assertIn("candidate: all checks pass / cases: 1/2 (50%)", out)
        self.assertNotIn("ynthetic", out)

    def test_changed_or_missing_run_cases_are_not_scored(self) -> None:
        self.cli("prepare", "mine", "--cases", str(self.save()))
        self.vote_all("mine")
        copy = self.root / "runs" / "mine" / "cases.json"
        original = copy.read_bytes()
        for change in (original.replace(b"Leave it.", b"Shut it."), original + b"\n", None):
            with self.subTest(change=change and change[-20:]):
                copy.unlink() if change is None else copy.write_bytes(change)
                code, out, err = self.cli("score", "mine")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("changed after it was prepared", err)
                self.assertFalse((copy.parent / "report.html").exists())
        copy.write_bytes(original)
        self.assertEqual(self.cli("score", "mine")[0], 0)

    def test_invalid_cases_leave_no_run_behind(self) -> None:
        self.data["cases"][1]["id"] = "gate"
        code, _, err = self.cli("prepare", "mine", "--cases", str(self.save()))
        self.assertEqual(code, 1)
        self.assertIn("case 2, id", err)
        self.assertFalse((self.root / "runs" / "mine").exists())

    def test_browser_resumes_only_the_same_cases(self) -> None:
        run = self.root / "review"
        with redirect_stdout(io.StringIO()):
            Review(run, self.save())
        self.assertEqual(Review(run).data["edition"], "Test cases")
        Review(run, self.file)
        self.data["cases"][0]["prompt"] = "Changed."
        with self.assertRaisesRegex(ValueError, "prepared from different cases"):
            Review(run, self.save())


class BlindingTests(CasesTestCase):
    def test_printed_packet_id_does_not_give_away_a_one_case_file(self) -> None:
        one = {"edition": "One", "cases": self.data["cases"][:1]}
        matches = 0
        for n in range(64):
            with patch("eval_core.secrets.token_hex", return_value=f"{n:032x}"):
                packet = assignment(one, make_key(demo=False))
            matches += packet.role("gate", "A") == ROLES[int(packet.id[:2], 16) % 2]
        self.assertTrue(16 < matches < 48, matches)

    def test_runs_from_before_version_2_keep_their_order(self) -> None:
        packet = assignment(frozen(), {"dataset_sha256": PIN, "mode": "review", "salt": "ab" * 16})
        self.assertEqual(packet.id, "ffdc1fce1244f08d585cae61a44fabe07fc90a4f48eeec3e32d588c4a304b828")
        self.assertEqual(packet.side_a, {
            "foldout-loan": "candidate", "shelf-placard": "baseline", "pleated-wrap": "candidate",
            "tab-list": "baseline", "credit-slip": "candidate"})

    def test_nothing_shown_before_reveal_names_a_role(self) -> None:
        for case in self.data["cases"]:
            case["demo_vote"] = {"prefer": "tie", "reason": "Scripted secret."}
        self.data["cases"][0]["outputs"]["candidate"]["decision"] = "hidden-decision"
        run = self.root / "review"
        with redirect_stdout(io.StringIO()):
            Review(run, self.save())
        with running(run) as port:
            status, api = request(port, "/api/review")
            self.assertEqual(status, 200)
            for route in ("/cases.json", "/key.json", "/report", "/runs/review/cases.json", "/../cases.json"):
                self.assertEqual(request(port, route)[0], 404)
        self.assertEqual({p.name for p in (run / "reviewer").iterdir()}, {"ballot.json", "review.html"})
        given = [api] + [p.read_text(encoding="utf-8") for p in (run / "reviewer").iterdir()]
        for shown in given:
            for secret in (*ROLES, "hidden-decision", "disposition", "demo_vote", "Scripted secret",
                           read_object(run / "key.json")["salt"]):
                self.assertNotIn(secret, shown.lower() if secret.islower() else shown)

    def test_warns_when_the_text_itself_names_a_role(self) -> None:
        self.data["cases"][0]["outputs"]["candidate"]["text"] = "As the Candidate system, I say leave it."
        _, _, err = self.cli("prepare", "mine", "--cases", str(self.save()))
        self.assertIn("can break the blinding: gate\n", err)
        self.assertNotIn("sum", err)

    def test_hostile_text_stays_text_in_every_view(self) -> None:
        def filled(value: str) -> dict:
            data = deepcopy(BASE)
            data["edition"], data["policy"]["R-1"] = value, value
            policy, coding = data["cases"]
            policy["prompt"] = value
            policy["expected"]["decision"] = value
            coding["tests"] = {value: {"input": value, "want": [value]}}
            for role in ROLES:
                policy["outputs"][role].update(text=value, decision=value)
                coding["outputs"][role].update(text=value, observed={value: {value: 1}})
            return data

        views = {}
        for name, value in (("plain", "word"), ("hostile", HOSTILE)):
            self.assertEqual(self.cli("prepare", name, "--cases", str(self.save(filled(value))))[0], 0)
            with running(self.root / "runs" / name) as port:
                state = json.loads(request(port, "/api/review")[1])
            self.assertEqual(state["cases"][0]["prompt"], value)
            self.assertEqual(json.loads(state["cases"][1]["examples"][value]["input"]), value)
            self.vote_all(name, "tie", value)
            code, out, _ = self.cli("score", name)
            self.assertEqual(code, 0)
            self.assertTrue(out.isascii())
            run = self.root / "runs" / name
            pages = (run / "reviewer" / "review.html", run / "report.html")
            views[name] = [Tags(p.read_text(encoding="utf-8")) for p in pages]
        for plain, hostile in zip(views["plain"], views["hostile"], strict=True):
            self.assertEqual(hostile.tags, plain.tags)
            self.assertGreater(plain.shown.count("word"), 5)
            self.assertIn(HOSTILE, hostile.shown)

    def test_long_numbers_reach_the_browser_unrounded(self) -> None:
        coding = self.data["cases"][1]
        coding["tests"]["pair"]["want"] = coding["outputs"]["baseline"]["observed"]["pair"] = 12345678901234567890
        coding["outputs"]["candidate"]["observed"]["pair"] = 1.0
        run = self.root / "review"
        with redirect_stdout(io.StringIO()):
            Review(run, self.save())
        with running(run) as port:
            shown = json.loads(request(port, "/api/review")[1])["cases"][1]
        self.assertEqual(shown["examples"]["pair"]["want"], "12345678901234567890")
        self.assertEqual({r["observed"]["pair"] for r in shown["responses"].values()}, {"12345678901234567890", "1.0"})
