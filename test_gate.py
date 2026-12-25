import json
from copy import deepcopy

from eval_core import ROOT, Check
from gate import caution, mcnemar
from test_cases import BASE, CasesTestCase

EXAMPLE = str(ROOT / "examples" / "support-replies.json")


class GateTests(CasesTestCase):
    def test_mcnemar_matches_hand_computed_values(self) -> None:
        for lost, won, p in (
            (0, 0, 1.0),           # nothing to test
            (1, 0, 1.0),           # 2 * 1/2
            (5, 0, 0.0625),        # 2 * 1/32
            (6, 0, 0.03125),       # 2 * 1/64
            (3, 3, 1.0),           # 2 * (1+6+15+20)/64 is over 1, so 1
            (8, 2, 0.109375),      # 2 * (1+10+45)/1024
            (9, 1, 0.021484375),   # 2 * (1+10)/1024
        ):
            with self.subTest(lost=lost, won=won):
                self.assertEqual(mcnemar(lost, won), p)
                self.assertEqual(mcnemar(won, lost), p)

    def test_caution_follows_the_number_of_discordant_cases(self) -> None:
        self.assertIn("Too few cases to conclude anything", caution(5, 0))
        self.assertIn("favors the baseline", caution(6, 0))
        self.assertIn("favors the candidate", caution(1, 9))
        self.assertIn("could easily be chance", caution(8, 2))

    def test_example_fails_the_gate_and_names_its_regressions(self) -> None:
        code, out, err = self.cli("check", "--cases", EXAMPLE, "--json", str(self.root / "gate.json"))
        self.assertEqual((code, err), (1, ""))
        self.assertIn("late-refund\n", out)
        self.assertIn('"recorded test: leading-zeros": expected "00731", recorded "731"', out)
        self.assertIn("Too few cases to conclude anything", out)
        saved = json.loads((self.root / "gate.json").read_text(encoding="utf-8"))
        self.assertEqual([c["id"] for c in saved["regressions"]], ["late-refund", "extract-order-number"])
        self.assertEqual((saved["improvements"], saved["both_fail"]), (["willow-on-gas"], ["engraving"]))
        self.assertEqual((saved["gate"], saved["passed"]), ("fail", {"baseline": 8, "candidate": 7}))
        self.assertEqual(saved["mcnemar"]["p_value"], 1.0)

    def test_limits_decide_the_exit_code(self) -> None:
        for options, code in (
            ((), 1),
            (("--max-regressions", "1"), 1),
            (("--max-regressions", "2"), 0),
            (("--max-regressions", "2", "--min-pass-rate", "0.7"), 0),
            (("--max-regressions", "2", "--min-pass-rate", "0.71"), 1),
        ):
            with self.subTest(options=options):
                self.assertEqual(self.cli("check", "--cases", EXAMPLE, *options)[0], code)

    def test_only_a_baseline_pass_can_regress(self) -> None:
        both = deepcopy(BASE)
        both["cases"][0]["outputs"]["baseline"]["decision"] = "open"
        code, out, _ = self.cli("check", "--cases", str(self.save(both)))
        self.assertEqual(code, 0)
        self.assertIn("Fail for both: 1\n  gate", out)
        self.assertEqual(self.cli("check", "--cases", str(self.save(both)), "--min-pass-rate", "0.6")[0], 1)

    def test_bad_input_exits_2_and_writes_nothing(self) -> None:
        report = self.root / "gate.json"
        self.data["cases"][0]["kind"] = "essay"
        self.save()
        for argv in (("--cases", str(self.file)), ("--cases", str(self.root / "missing.json")),
                     ("--cases", str(self.root))):
            with self.subTest(argv=argv):
                code, out, err = self.cli("check", *argv, "--json", str(report))
                self.assertEqual((code, out, report.exists()), (2, "", False))
                self.assertTrue(err.startswith("Error: "))
        for option in (("--max-regressions", "-1"), ("--min-pass-rate", "90"), ("--min-pass-rate", "nan")):
            with self.subTest(option=option), self.assertRaises(SystemExit) as caught:
                self.cli("check", "--cases", EXAMPLE, *option)
            self.assertEqual(caught.exception.code, 2)

    def test_json_cannot_overwrite_the_cases(self) -> None:
        before = self.save().read_bytes()
        self.assertEqual(self.cli("check", "--cases", str(self.file), "--json", str(self.file))[0], 2)
        self.assertEqual(self.file.read_bytes(), before)

    def test_values_that_python_calls_equal_are_still_different(self) -> None:
        for want, got, same in ((1, True, False), (1, 1.0, False), (0, False, False), ("1", 1, False),
                                (None, None, True), ({"a": 1, "b": 2}, {"b": 2, "a": 1}, True)):
            with self.subTest(want=want, got=got):
                self.assertEqual(Check("value", want, got).passed, same)

    def test_expected_citations_may_come_in_any_order(self) -> None:
        self.data["policy"]["A-2"] = "Lock it."
        self.data["cases"][0]["expected"]["citations"] = ["R-1", "A-2"]
        self.data["cases"][0]["outputs"]["baseline"]["text"] = "Shut and lock it [R-1] [A-2]."
        _, out, _ = self.cli("check", "--cases", str(self.save()))
        self.assertIn("baseline: all checks pass 2/2 (100%)", out)
