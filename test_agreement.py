import json
from pathlib import Path

from agreement import kappa
from eval_core import frozen, read_object
from test_cases import CasesTestCase
from workbench import load_run


class AgreementTests(CasesTestCase):
    def review(self, name: str, *preferred: str, score: bool = True) -> Path:
        """A completed run whose ballot votes for these roles, whatever its own A/B order is."""
        self.assertEqual(self.cli("prepare", name)[0], 0)
        run = self.root / "runs" / name
        _, packet = load_run(run)
        path = run / "reviewer" / "ballot.json"
        submitted = read_object(path)
        for case, role in zip(frozen()["cases"], preferred, strict=True):
            i = case["id"]
            choice = next((side for side in ("A", "B") if packet.role(i, side) == role), role)
            submitted["votes"][i] = {"choice": choice, "reason": f"{name} on {i}"}
        path.write_text(json.dumps(submitted), encoding="utf-8")
        if score:
            self.assertEqual(self.cli("score", name)[0], 0)
        return run

    def test_kappa_matches_hand_computed_values(self) -> None:
        table = [("yes", "yes")] * 20 + [("yes", "no")] * 5 + [("no", "yes")] * 10 + [("no", "no")] * 15
        for first, second, value in (
            (*map(list, zip(*table)), 0.4),        # agree 0.7, chance 0.5*0.6 + 0.5*0.4 = 0.5
            (["a", "b"], ["b", "a"], -1.0),        # agree 0, chance 0.5
            (["a", "b"], ["a", "b"], 1.0),
            (["a"] * 4, ["a", "a", "b", "b"], 0.0),  # agree 0.5, chance 1*0.5
            (["a", "a"], ["b", "b"], 0.0),         # agree 0, chance 0
            (["a", "a"], ["a", "a"], None),        # chance 1
        ):
            with self.subTest(first=first[:4], second=second[:4]):
                self.assertEqual(kappa(first, second), value)

    def test_votes_are_compared_by_role_not_by_letter(self) -> None:
        first = self.review("ann", "candidate", "candidate", "baseline", "tie", "abstain")
        second = self.review("bo", "candidate", "baseline", "baseline", "tie", "tie")
        self.assertNotEqual(read_object(first / "key.json")["salt"], read_object(second / "key.json")["salt"])
        code, out, _ = self.cli("agree", "ann", "bo")
        self.assertEqual(code, 0)
        self.assertIn("Raw agreement: 3/5 (60%)", out)
        self.assertIn("Cohen's kappa: 0.47", out)  # chance (2*1 + 1*2 + 1*2 + 1*0)/25; (15-6)/(25-6) = 9/19
        self.assertIn('    pleated-wrap\n      ann: candidate, "ann on pleated-wrap"\n'
                      '      bo: baseline, "bo on pleated-wrap"\n', out)
        self.assertIn('      ann: abstain, "ann on shelf-placard"\n      bo: tie, "bo on shelf-placard"\n', out)
        self.assertNotIn("foldout-loan", out)

    def test_three_reviewers_give_three_pairs_and_undefined_kappa_is_said(self) -> None:
        for name in ("ann", "bo", "cy"):
            self.review(name, *["tie"] * 5)
        _, out, _ = self.cli("agree", "ann", "bo", "cy")
        for pair in ("ann and bo", "ann and cy", "bo and cy"):
            self.assertIn(pair, out)
        self.assertEqual(out.count("kappa: undefined, expected agreement is 1"), 3)

    def test_an_open_ballot_is_never_opened(self) -> None:
        self.review("ann", *["candidate"] * 5)
        run = self.review("bo", *["baseline"] * 5, score=False)
        code, out, err = self.cli("agree", "ann", "bo")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("bo is not revealed", err)
        (run / "report.html").write_text("", encoding="utf-8")
        code, out, err = self.cli("agree", "ann", "bo")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("does not match its revealed report", err)

    def test_refuses_votes_that_cannot_be_compared(self) -> None:
        run = self.review("ann", *["candidate"] * 5)
        self.cli("prepare", "other", "--cases", str(self.save()))
        self.vote_all("other")
        self.cli("score", "other")
        self.cli("demo", "script")
        for runs, message in ((("ann", "other"), "judged different cases"), (("ann", "script"), "scripted demo"),
                              (("ann", "ann"), "at least two different"), (("ann",), "at least two different")):
            with self.subTest(runs=runs):
                code, out, err = self.cli("agree", *runs)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(message, err)
        self.review("bo", *["candidate"] * 5)
        ballot = run / "reviewer" / "ballot.json"
        edited = ballot.read_text(encoding="utf-8").replace("ann on tab-list", "Edited later")
        ballot.write_text(edited, encoding="utf-8")
        self.assertIn("ann: the ballot does not match", self.cli("agree", "ann", "bo")[2])
