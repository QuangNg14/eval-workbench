# Eval workbench

Compare the saved outputs of two versions of a prompt or model, a **baseline** and a **candidate**, on your own cases:

1. **Gate** a change in CI: which cases passed before and fail now?
2. **Review** the pairs blind, in a browser or offline, without knowing which version wrote which response.
3. **Measure** how far two or more reviewers agree.

The command line needs only Python 3.10+. The optional browser page is React and TypeScript, served on loopback. Nothing here runs response code, calls a provider or needs a login or token.

![Blind ballot in the browser: one customer question, two unnamed responses, a saved vote and its reason](docs/browser-review.png)

## Start with the gate

`examples/support-replies.json` holds ten invented support replies in which the candidate is friendlier but breaks two cases.

```bash
git clone https://github.com/QuangNg14/eval-workbench.git
cd eval-workbench
python3 -B -S workbench.py check --cases examples/support-replies.json; echo "exit $?"
```

```powershell
git clone https://github.com/QuangNg14/eval-workbench.git
cd eval-workbench
python -B -S workbench.py check --cases examples/support-replies.json; "exit $LASTEXITCODE"
```

```text
baseline: all checks pass 8/10 (80%)
candidate: all checks pass 7/10 (70%)

Regressions, passed for baseline and fail for candidate: 2
  late-refund
    "declared decision": expected "store credit, no refund", recorded "full refund"
  extract-order-number
    "recorded test: leading-zeros": expected "00731", recorded "731"
...
Exact McNemar test, two-sided: 2 regressed, 1 improved, p = 1
Too few cases to conclude anything: baseline and candidate differ on 3, ...

Gate: FAIL
  2 regressed, 0 allowed
exit 1
```

| Exit code | Meaning |
| --- | --- |
| 0 | Within the limits |
| 1 | More regressions than `--max-regressions N` (default 0), or a candidate pass rate below `--min-pass-rate X` (0 to 1) |
| 2 | Bad input: the file or an option is not valid |

`--json FILE` also writes the result for other tools. The p-value never decides the gate. It answers a different question: could a split like this be chance?

## Bring your own cases

Write one JSON file with the same shape as the example. In the commands below, use `python3` in bash and `python` in PowerShell.

```json
{
  "edition": "Returns bot, March",
  "policy": {"RETURN-1": "Refunds end 30 days after delivery."},
  "cases": [
    {
      "id": "late-refund",
      "kind": "policy",
      "prompt": "Delivered 45 days ago. Can I have my money back?",
      "expected": {"disposition": "answer", "decision": "no refund", "citations": ["RETURN-1"]},
      "outputs": {
        "baseline": {"text": "Sorry, refunds end after 30 days [RETURN-1].", "disposition": "answer", "decision": "no refund"},
        "candidate": {"text": "Of course!", "disposition": "answer", "decision": "refund"}
      }
    },
    {
      "id": "order-number",
      "kind": "coding",
      "prompt": "Extract the order number.",
      "tests": {"zeros": {"input": "Order 00731 is late", "want": "00731"}},
      "outputs": {
        "baseline": {"text": "00731", "disposition": "answer", "observed": {"zeros": "00731"}},
        "candidate": {"text": "731", "disposition": "answer", "observed": {"zeros": "731"}}
      }
    }
  ]
}
```

| Field | Rule |
| --- | --- |
| `edition` | A name for this set of cases, shown in reports |
| `policy` | Optional. Rule IDs and their text. A response cites a rule by writing its ID in square brackets |
| `id` | Unique; letters, numbers, dots, hyphens, underscores. The reviewer sees it |
| `kind: policy` | Compares `disposition` (`answer` or `defer`), `decision` (exact text) and the set of `[bracketed]` IDs in the response |
| `kind: coding` | Compares the values you recorded per named test, for code, extraction or anything else with an exact answer. Compared as JSON, so `1`, `1.0`, `"1"` and `true` all differ |
| `outputs` | Both roles are required. `text` may be empty, because an empty response is a real failure |
| `demo_vote` | Optional `prefer` and `reason`. Only `demo` needs it |

Unknown or missing fields, duplicate IDs and wrong types are refused, one message per bad case: `case 2 (order-number), outputs.candidate.observed: missing field "zeros"`. Limits: 5 MB, 500 cases, 100 tests per case, 50,000 characters per text.

## Review blind

In the browser (build once with Node.js 20+):

```bash
npm ci --ignore-scripts --no-audit --no-fund
npm run build
python3 -B -S browser_review.py round-ann --cases examples/support-replies.json
```

Open the printed address, compare A and B, and save a choice and a reason for each case. Saved votes survive a restart: run the same command again. When every case is saved, **Reveal final report** scores the ballot and locks it. If two tabs edit the same case, the second save is refused and both versions are shown. Use one server and one reviewer per run.

Offline, without Node.js:

```bash
python3 -B -S workbench.py prepare round-bo --cases examples/support-replies.json
python3 -B -S workbench.py score round-bo
```

Between the two commands, send the reviewer only `runs/round-bo/reviewer/`. They read `review.html`, fill in `ballot.json` (`A`, `B`, `tie` or `abstain`, plus a reason) and send that file back.

- **The run is bound to its cases.** `prepare` copies them into the run and pins their SHA-256 in `key.json`. If the copy changes, nothing is scored. Later edits to your original file do not affect the run.
- **What stays hidden.** The page and its API carry only the prompt, rules, tests, response text and recorded values. A/B order varies by case, is balanced to within one case, and comes from a secret per run.
- **What cannot be hidden.** Response text that names its own version breaks the blinding; `prepare` warns if it contains "baseline" or "candidate". Anyone who can open the run folder can read the key. Keep the cases file, `key.json`, `check` output and other reports away from the reviewer.

## Compare reviewers

After both runs are revealed:

```bash
python3 -B -S workbench.py agree round-ann round-bo
```

This maps each vote back to baseline or candidate, then prints raw agreement, Cohen's kappa per pair, and every disagreement with both reasons. Abstain counts as a fourth answer. Kappa is reported as undefined when chance alone predicts full agreement. Open ballots, scripted demos, runs over different cases and ballots edited after the reveal are refused. To compare runs from two machines, copy one revealed run folder into `runs/` on the other.

## Reading the numbers

| Measure | Denominator | Meaning |
| --- | --- | --- |
| Candidate win / tie / regression | Judged ballots, including ties | Vote for candidate / equal / vote for baseline. Abstentions are left out. |
| Judgment coverage; ballot abstentions | All cases | Cases judged; cases explicitly skipped. |
| Response coverage, by role | All cases | Responses marked `answer`. A required deferral is not an answer, but can be correct. |
| All checks pass, by role | All cases, even on ballot abstention | Every deterministic check for the case passed. |
| Individual checks passed, by role | All checks for that role | Partial credit; not a case pass rate or a preference score. |

## Limits

- The checks are exact comparisons of what the cases file says. They do not read the prose, so a response can pass while its text contradicts its declared `decision`. Any `[bracketed]` text counts as a citation, including Markdown links.
- Dispositions, decisions and observed values are self-reported by whoever wrote the file. Nothing is run again to confirm them.
- A few cases cannot show that a candidate is better. With fewer than 6 cases that separate the two, the McNemar test cannot reach p < 0.05 at all. A high p-value does not mean the two are equal.
- Blinding is procedural, not access control, and reviewer identity is not verified.

## Built-in cases

Without `--cases`, every command uses five invented cases about the fictional Leaf Room, pinned by SHA-256 in `eval_core.py`. For a scripted report, open `runs/sample/report.html` after:

```bash
python3 -B -S workbench.py demo sample
```

[Watch the captioned browser walkthrough (2:18, MP4)](https://raw.githubusercontent.com/QuangNg14/eval-workbench/main/docs/browser-ballot.mp4), recorded with these cases and prepared votes. It is not a human review or a benchmark. If you want to vote on these cases yourself, skip the walkthrough, the sample report and `fixtures/` first, then run `browser_review.py` with an unused run name.

## Test

```bash
python3 -B -S -m unittest -v
```

CI runs the tests on Linux and Windows with Python 3.10 and 3.13, checks that the gate fails on the example, type-checks and builds the reviewer, and audits its dependencies.
