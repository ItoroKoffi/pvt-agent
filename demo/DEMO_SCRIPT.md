# Demo script: pvt-agent (about 4 minutes)

Everything shown is a **replay** of saved final-evaluation runs
(`demo/replay.py`). No model is called during the demo, so it costs
nothing, takes no time and shows the same thing every time. The runs are
copied into `demo/runs/` (in git), so the demo works without the
gitignored `runs/` folder.

**Before the talk** (2 minutes):

```bash
cd ~/Desktop/CSC_Project && source .venv/bin/activate
python demo/replay.py --list                     # the six demo runs are there
```

- Make the terminal font large, about 110 columns wide, dark background.
- Open `results/final/charts/recall_precision_by_system.png` and
  `recovery_with_without.png` in an image viewer.
- Open the page image `data/pages/28_04_7_8_3_Reservoir_Fluid_Study_DST1/page_8.png`.

Each segment below gives the command and what to say. `--pause` waits
for Enter between steps; press `q` to skip to the end of a segment.

---

## TA video (5–7 minutes)

One script runs the whole recorded demo:

```bash
cd ~/Desktop/CSC_Project
bash demo/run_demo.sh
```

- **How it advances:** it prints a section title, then the page image to
  open beside the terminal, then the replay. It waits for Enter before
  the next section; `q` quits.
- **Options:**
  - `--step-pause` also pauses between the agent's steps inside a replay;
  - `--open` opens each page image in Preview for you;
  - `--no-pause` runs straight through, to check that everything works.
- **Before recording:** make the terminal font large (about 110 columns
  wide), and have the three code files below open in your editor.

| # | Section | Page image to open | Say |
|---|---|---|---|
| — | Intro (no terminal, ~30 s) | — | "PVT-Agent extracts fluid-property data from scanned 1968–1998 lab reports, checks each value against reservoir-engineering rules, and goes back to the page when a check fails. Everything you'll see is a replay of saved test runs, so no model is called." |
| 1 | Check → reread → fix (~1 min) | `data/pages/28_04_7_8_3_Reservoir_Fluid_Study_DST1/page_8.png` | "I corrupted about 10% of the extractor's first readings on purpose. At step 18 three checks flag an oil density of 0.07 g/cc: out of range, against the trend, and a tenth of its neighbours. The agent rereads exactly that row and fixes it to 0.7176 at step 21." |
| 2 | Correlation check (~1 min) | `data/pages/97_05_2_4_3(2X)_Reservoir_Fluid_Study_DST_6/page_7.png` | "Here the bubble point was corrupted to 59,900 psi. Rule R7 compares it with the Standing and Vasquez-Beggs correlations (about 5,200) and calls it a decimal shift. The reread gives 5,990, fixed at step 32, next to some unit respellings, the weakness I'll mention at the end." |
| 3 | A clean test run (~45 s) | `data/pages/28_04_7_8_3_Reservoir_Fluid_Study_DST1/page_7.png` | "This is the agent on a test report it never saw during development. Every value has its unit as printed, the test, the pressure and the source page. Against the labels it found 97.6%, with every number, unit and page right." |
| — | Code tour (~2 min, at the pause after section 3) | — | See below. |
| 4 | Official results (~45 s) | — | "On 8 test reports, 3 runs each, the agent finds 79.6% of labeled values, against 58.8% for RAG and 20.5% for direct extraction, with the best precision (89.9%). With recovery, 42.5% of injected errors end fixed, against 21.8% without." |
| 5 | Tests (~15 s) | — | "Finally the test suite: 338 tests of the units, rules, scorer, labeling and agent tools, all passing." |

**Code tour.** Open these files during the pause after section 3, one
minute or less each.

- `src/pvt_agent/agent/harness.py`, the agent loop:
  - `run_agent` (line 105);
  - the loop `while steps < cfg.max_steps` (line 160), with the cost-cap
    check right below it (line 161);
  - one model call per step (line 174);
  - each tool call run by the toolbox (line 194);
  - the forced submit at the step budget (line 224).

  Say: "There is no framework. It's one readable loop: call the model,
  run its tool calls, log everything to a trace, and stop at submit, the
  step budget or the cost cap."
- `src/pvt_agent/validation/rules.py`, the checks:
  - `r12_table_consistency` (line 927): read its docstring aloud;
  - the list of all twelve rules, `ALL_RULES` (line 976);
  - `run_checks` (line 983).

  Say: "R12 compares each value with the rest of its table. One printed
  column has one unit and one basis, so a single row in psia when the
  table is psig, or a unit borrowed from the next column, gets flagged."
- `src/pvt_agent/eval/score.py`, the scorer:
  - `score` (line 261);
  - `can_match` (line 243), which pairs by property, test type and
    pressure;
  - `value_matches` (line 221), within 0.5% after unit conversion;
  - `score_unit_text` (line 160), which compares units up to typography.

  Say: "All three systems are scored by this same code: recall, precision,
  value, unit and page accuracy."

If anything fails while recording, the plain-text output of every replay
is in `demo/transcripts/`, and "If something fails" below lists the
fallbacks.

---

## 0:00 – 0:30 The problem (no terminal)

> "These are scanned lab reports from 1968 to 1984, published by the
> Norwegian Offshore Directorate: typewritten tables of
> pressure-volume-temperature data. I want every value out, with its unit
> as printed, its test and conditions, and the page it came from. Then I
> want it checked the way a reservoir engineer would check it. An LLM
> can read a page. The question is whether an agent that checks its own
> work, and goes back to the page when a check fails, does better than
> plain extraction or plain RAG."

## 0:30 – 1:15 A clean run: what the agent produces

```bash
python demo/replay.py agent-20261108-051556-5999 --compact --steps 36-39 --score --max-values 12
```

> "This is the agent on the 7/8-3 report, a test report it never saw
> during development. Each step is one tool call: here it rereads one
> line on page 2 to get the unit exactly as printed, runs the checks, and
> submits. *(point at the table)* Every value carries its unit as
> printed, the test type, the pressure and the source page. The check
> marks are against the hand labels: 97.6% of the labeled values found,
> and every number, unit and page right."

## 1:15 – 2:15 The core idea: check, look again, fix

```bash
python demo/replay.py perturb-agent-20261108-200059 --compact --steps 18-21 --rules R2,R3,R7 --no-table --pause
```

> "To test self-correction, I corrupt about 10% of the extractor's first
> readings on purpose: a decimal shift, swapped digits, the wrong unit.
> *(step 18)* The checks catch them on engineering grounds. An oil
> density of 0.07 g/cc is outside the plausible range (R2). Density
> should rise as pressure drops, and here it falls (R3). The value is a
> tenth of its neighbours (R7). *(step 19)* The agent doesn't guess. It
> goes back to page 8 with a targeted reread of exactly that row.
> *(step 21)* The fresh reading says 0.7176, and it fixes the value,
> citing the rules."

Optionally show `page_8.png`: "this is the row it reread."

## 2:15 – 2:50 Engineering knowledge in the checks (pick one)

**A. A correlation check** (Standing / Vasquez-Beggs):

```bash
python demo/replay.py perturb-agent-20261108-085212 --compact --steps 20-23 --rules R7 --no-table
```

> "Here the bubble-point pressure was corrupted to 59,900 psi. The check
> compares it with the Standing and Vasquez-Beggs correlations, computed
> from the report's own GOR, gas gravity, API and temperature. The
> correlations say about 5,200, eleven times less, so it is a decimal
> shift. The reread of page 7 gives 5,990."

**B. DL vs separator basis:**

```bash
python demo/replay.py agent-20261108-051536-c94e --compact --steps 26-29 --no-table
```

> "Rs and Bo mean different things in different tests. In a differential
> liberation they are per barrel of *residual* oil; after a separator
> test, per barrel of *stock-tank* oil. The agent keeps the printed basis
> with each value, so validation can convert and compare them correctly.
> On this report it got 24 of 25 DL values and all 16 separator values
> right."

## 2:50 – 3:40 Results, honestly (charts)

Show `results/final/charts/recall_precision_by_system.png`:

> "On the 8 test reports, 3 runs each, the agent finds 80% of the
> labeled values: RAG finds 59% and direct extraction 21%. It also has
> the best precision, 90%. Value accuracy is high for all three."

Show `results/final/charts/recovery_with_without.png`:

> "With recovery switched on, the agent ends with about twice as many
> corrupted values fixed as without it (43% against 22%). It broke one
> correct number in 16 runs."

> "Two honest caveats from the error analysis. First, the unit checker
> was built on the dev reports and doesn't know spellings like
> 'centipoises' or 'Gms/Cc'. On the test set it flagged half of all
> correct values, and the agent spent effort rewriting unit spellings.
> That is behind its lower unit score and three of its five runs that
> never submitted. Second, the agent never asks. In evaluation mode it
> is told nobody is there. But even in interactive mode, with a person
> at the terminal, it didn't ask once on a report full of ambiguities.
> It writes its doubts into flags instead."

## 3:40 – 4:00 Close

> "So: an agent that keeps provenance, checks its own readings with
> reservoir-engineering rules, and goes back to the page when a check
> fails. It beats plain extraction and RAG on recall and precision. The
> next step is clear from the analysis: a wider unit vocabulary in the
> checks."

---

## Interactive-mode test: does the agent ask when it should?

Run once on 2026-11-09, after the evaluation, at Itoro's request; it is
not part of the official results. The command:

```bash
yes "No further information from me: keep the value as printed and flag your doubt in the value's flags." \
  | python -m pvt_agent.run --report 7/12-6 --mode interactive --final --allow-test
```

- The frozen agent was used, with the same final-mode models.
- In interactive mode the prompt says `ask_user` "reaches a person at the
  terminal; use it only for a real ambiguity".
- Any question would have received the fixed, neutral answer above.
- 7/12-6 was chosen for its real ambiguities: the out-of-trend 2.0664,
  the "Well N-4A" header on pp.12 and 15, and three CCEs at different
  temperatures with different saturation pressures.
- Run `agent-20261109-225757-e39f` (in `demo/runs/`; log in
  `demo/interactive_7_12_6.log`) cost $0.050 and submitted 149 values in
  40 steps.

**What happened: the agent never called `ask_user`.**

- **R9 suggested asking 14 times.** Each time it was two values for the
  same quantity at the same conditions, for example a stock-tank GOR of
  2 on p.19 and 60 on p.21. All 14 were shown to the agent; it did
  nothing with them, and they were still open at submit. These pairs
  come from the report's two separator tests (stages 520-140-30-0 and
  520-125-0 psig), which R9 can't tell apart (a known rule limit, decision
  `C:rule_flag_keep`). So asking would have cost the user's time for
  nothing here.
- **One real ambiguity was handled with flags, and handled right.** R4
  complained about relative volumes below 1 in the 60 °F and 180 °F
  tables. The agent flagged five of them "unresolved". Its explanation
  is correct: those are separate CCEs with their own saturation
  pressures, "not comparable with the 300F Pb of 1602 PSIG".
- **It didn't notice the other traps:**
  - 2.0664 was kept as printed, with no rule and no flag;
  - the N-4A header was never mentioned. p.15 was added (21 values);
  - p.12, the rotated DL table, is again missing from the page index,
    and the run took nothing from it.
- **Score against the labels:** recall 62.6%, precision 95.2%, value
  99%, unit 100%, page 97%. The missing p.12 (69 labels) explains the
  recall.

So the agent prefers to settle doubts itself, with flags. It asked
nothing even where the only rule that suggests asking fired, and in this
report those firings were false alarms. Whether it would ask on an
ambiguity that no rule can settle is not shown by one run.

Replay the run with:

```bash
python demo/replay.py agent-20261109-225757-e39f --compact --rules R4,R9
```

## If something fails

| problem | fallback |
|---|---|
| `replay.py` errors, or the venv is missing | Show the saved text: `cat demo/transcripts/1_clean_run_7_8_3.txt`, `2_detect_reread_fix_7_8_3.txt`, `3_dl_vs_separator_basis_7_12_6.txt`, `4_correlation_check_2_4_3.txt` (plain text, no Python needed). |
| No terminal at all (projector only) | Open the same `.txt` files in any editor, or skip straight to the charts in `results/final/charts/`. |
| `--pause` waits when it shouldn't (not a terminal) | Drop `--pause`; the segment prints at once. |
| Colors garble on the projector | Add `--no-color`. |
| Running over time | Skip segment 2:15–2:50 (it's an option, not a step). |
| Someone asks for a live run | Don't run live: a run takes about 15 minutes, uses the free extractor's daily quota, and can hit rate limits. Say so, and offer the replay of the same run. |
| `data/pages` missing on the demo machine | The page paths still print (marked "not rendered"). Show the page from `demo/transcripts` instead. |

The numbers quoted come from `results/final/README.md` (official) and
`docs/error_analysis.md` (post-hoc).
