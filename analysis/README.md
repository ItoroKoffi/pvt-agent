# Post-hoc error analysis

Scripts behind `docs/error_analysis.md`. They are **read-only**: nothing
here changes the agent, rules, prompts, conventions, scorer, labels or
`results/final/`. They were written after the final evaluation, so they
are analysis, not part of the frozen system.

They read the official run list (`results/final/manifest.jsonl`, through
`scripts/final_eval.load_done`), each run's folder under `runs/` (local and
gitignored: traces, records, perturb files) and the final labels. No test
page or OCR text is opened, so R11 (the OCR cross-check) is never re-run:
where flags are recomputed, R11 comes from what the agent was shown or
from the official counts (see `false_alarms.py`).

```bash
python analysis/run_all.py            # every script; tables to analysis/out/*.md
python analysis/false_fixes.py        # or one at a time
```

| Script | Question |
|---|---|
| `common.py` | loading runs and traces; replaying the agent's working record |
| `unit_classes.py` | is a unit difference spelling, a different unit, wrong or missing |
| `false_fixes.py` | 1. the 206 false fixes: what changed, which check, net effect per seed |
| `no_recovery_paths.py` | 2. how the no-recovery agent "recovered" 21.8% |
| `false_alarms.py` | 3. checks naming uncorrupted values, by rule; R1 by unit text |
| `unit_errors.py` | 4. unit mismatches in the clean runs, by class and origin |
| `non_submits.py` | 5. the 5 agent runs that didn't submit |
| `extras_15_9_19A.py` | 6. the extras behind low precision on 15/9-19 A |
| `escalations.py` | 7. findings that suggest ask_user, and what the agent did |
| `demo_values.py` | 8. 2.0664, the N-4A header and the "spurious" point |
| `dev_vs_test.py` | 9. agent metrics on dev and test |
| `sensitivity_15_9_19A.py` | 15/9-19 A rescored against corrected labels (in memory only; the label file is unchanged) |
