#!/usr/bin/env python3
"""
final_eval.py - the final test-set evaluation, resumable.

Runs the frozen agent (agent-freeze-v2) and both baselines on the 8 test
reports in final mode (EXTRACTOR_MODEL, no fallback), then the
error-injection evaluation. The protocol was fixed by Itoro on 2026-11-07,
before any system ran on a test report:

  clean   3 runs per test report of each system: agent (pvt_agent.run),
          conventional RAG (baselines.rag), direct extraction from the OCR
          text (baselines.direct).
  inject  per test report: the agent with recovery (seeds 7 and 8), the
          agent without recovery (seed 7), and rules-only detection on the
          RAG and direct records of every clean run (seeds 7 and 8).

Resumable. Every finished job is appended to results/final/manifest.jsonl
with its run folder; a job whose run folder holds its summary
(summary.json for clean runs, perturb.json for injection) is skipped on
the next start. A run that crashed leaves no summary and is run again.

Provenance. Before the first job the script checks that all 8 test labels
pass check_labels, that the frozen paths match the tag (check_frozen) and
that src/ and scripts/ have no uncommitted changes. Each summary gets the
commit hash and the protocol name added; the model ids are already in it.
The run's summary, score and perturb files are copied to
results/final/runs/<job key>/ so the results can be rebuilt from git.

Rate limits. At most --workers jobs run at once (default 2), started at
least 2 s apart (run ids carry the second). If a run loses extractor calls
to HTTP 429 after all retries, the rest of the queue runs one at a time;
if it lost more than half its extractor calls, the queue stops, because
the free model's daily quota is probably used up and later runs would
only measure that. A run that lost any extractor call to 429 is not
counted as done (load_done), so the next start runs it again: a lost
call measures the quota and the schedule, not the system. The rejected
run stays in the manifest and its folder in runs/. Rule added on
2026-11-08, when the daily free-model quota ran out during the
injection phase (two agent runs on 34/10-1), before their results were
looked at; no clean run had lost a call.

Crash fixes. After a documented crash fix (docs/findings.md, "Bug fixes
after the freeze"), every run it affects is run again: a run that crashed
has no summary, and a finished run that hit the bug is marked with
--invalidate KEY --reason TEXT, which appends an "invalidated" record to
the manifest. The run's folder and earlier record stay for the audit.

--systems runs only the named systems (e.g. rag_rules,direct_rules, which
make no LLM calls and can run while the quota is used up).

Usage:
  python scripts/final_eval.py --phase clean          # clean runs only
  python scripts/final_eval.py --phase inject         # error injection (after clean)
  python scripts/final_eval.py --dry-run --phase all  # list the jobs and what is done
  python scripts/final_eval.py --phase inject --systems rag_rules,direct_rules
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import check_labels
from pvt_agent import llm
from pvt_agent.labeling import check_frozen, final_path
from pvt_agent.paths import PROJECT_ROOT, RUNS_DIR
from pvt_agent.splits import ids_in, load_splits

PROTOCOL = "final-2026-11-07"
OUT = PROJECT_ROOT / "results" / "final"
MANIFEST = OUT / "manifest.jsonl"
LOGS = OUT / "logs"
REPS = (1, 2, 3)
AGENT_SEEDS = (7, 8)
NORECOVERY_SEEDS = (7,)
BASELINE_SEEDS = (7, 8)
LAUNCH_GAP_S = 2.0
PY = sys.executable
RUN_DIR_RE = re.compile(r"-> (\S*runs/[^\s/]+)")


@dataclass(frozen=True)
class Job:
    """One run of the protocol."""

    key: str  # e.g. clean/agent/7_12_6/r1 or inject/rag/7_12_6/r2-s7
    phase: str  # clean | inject
    system: str  # agent | rag | direct | agent_recovery | agent_norecovery | rag_rules | direct_rules
    report_id: str
    rep: int | None
    seed: int | None
    needs: str | None = None  # key of the clean run whose record it corrupts

    @property
    def summary_name(self) -> str:
        return "summary.json" if self.phase == "clean" else "perturb.json"


def short(report_id: str) -> str:
    """Wellbore as a path-safe key part: 7/12-6 -> 7_12_6."""
    return re.sub(r"[^0-9A-Za-z]+", "_", load_splits()[report_id].wellbore).strip("_")


def jobs_for(phase: str) -> list[Job]:
    """All jobs of a phase, interleaved by report so parallel jobs differ in report."""
    reports = ids_in("test")
    out: list[Job] = []
    if phase in ("clean", "all"):
        for rep in REPS:
            for system in ("agent", "rag", "direct"):
                for rid in reports:
                    out.append(Job(f"clean/{system}/{short(rid)}/r{rep}", "clean", system,
                                   rid, rep, None))
    if phase in ("inject", "all"):
        for rid in reports:
            for s in AGENT_SEEDS:
                out.append(Job(f"inject/agent_recovery/{short(rid)}/s{s}", "inject",
                               "agent_recovery", rid, None, s))
            for s in NORECOVERY_SEEDS:
                out.append(Job(f"inject/agent_norecovery/{short(rid)}/s{s}", "inject",
                               "agent_norecovery", rid, None, s))
        for rid in reports:
            for base in ("rag", "direct"):
                for rep in REPS:
                    for s in BASELINE_SEEDS:
                        out.append(Job(f"inject/{base}_rules/{short(rid)}/r{rep}-s{s}", "inject",
                                       f"{base}_rules", rid, rep, s,
                                       needs=f"clean/{base}/{short(rid)}/r{rep}"))
    return out


def command(job: Job, done: dict[str, dict]) -> list[str]:
    """The command line of a job (all in final mode, test reports allowed)."""
    rid = job.report_id
    if job.system == "agent":
        return [PY, "-m", "pvt_agent.run", "--report", rid, "--mode", "eval",
                "--final", "--allow-test"]
    if job.system in ("rag", "direct"):
        return [PY, "-m", f"pvt_agent.baselines.{job.system}", "--report", rid,
                "--final", "--allow-test"]
    base = [PY, "-m", "pvt_agent.eval.perturb_eval", "--report", rid, "--final",
            "--allow-test", "--seed", str(job.seed)]
    if job.system == "agent_norecovery":
        return base + ["--no-recovery"]
    if job.system.endswith("_rules"):
        return base + ["--baseline", done[job.needs]["run_dir"]]
    return base


# --------------------------------------------------------------------------
# Manifest
# --------------------------------------------------------------------------


def load_done() -> dict[str, dict]:
    """Finished jobs whose run folder still holds the summary, by key.

    A run that lost extractor calls to HTTP 429 is not done: it is run
    again (see the module docstring, "Rate limits").
    """
    done: dict[str, dict] = {}
    if MANIFEST.exists():
        for line in MANIFEST.read_text().splitlines():
            rec = json.loads(line)
            if rec.get("invalidated"):
                done.pop(rec["key"], None)  # a crash fix marked this run as affected
            elif rec.get("summary_ok") and not rec.get("rate_limited_calls"):
                done[rec["key"]] = rec  # a later record of the same key wins
    return {k: r for k, r in done.items() if (Path(r["run_dir"]) / r["summary_file"]).exists()}


def append_manifest(rec: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with MANIFEST.open("a") as f:
        f.write(json.dumps(rec) + "\n")


def git_commit() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, capture_output=True,
                          text=True, check=True).stdout.strip()


def preflight() -> str:
    """Labels pass check_labels, the freeze holds, code is committed; returns HEAD."""
    labels = [final_path(rid) for rid in ids_in("test")]
    missing = [p.name for p in labels if not p.exists()]
    if missing:
        raise SystemExit(f"test labels missing: {missing}")
    if check_labels.main([str(p) for p in labels]) != 0:
        raise SystemExit("test labels fail check_labels; not running the evaluation")
    check_frozen()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "src", "scripts"],
                           cwd=PROJECT_ROOT, capture_output=True, text=True).stdout.strip()
    if dirty:
        raise SystemExit(f"uncommitted changes in src/ or scripts/:\n{dirty}")
    return git_commit()


# --------------------------------------------------------------------------
# After a run
# --------------------------------------------------------------------------


def rate_limit_failures(run_id: str) -> tuple[int, int]:
    """(extractor calls of the run that failed with 429 after retries, extractor calls)."""
    failed = total = 0
    extractor = llm.env("EXTRACTOR_MODEL")
    log = RUNS_DIR / "llm_calls.jsonl"
    if not log.exists():
        return 0, 0
    with log.open() as f:
        for line in f:
            if f'"{run_id}"' not in line:
                continue
            d = json.loads(line)
            if d.get("run_id") != run_id or str(d.get("model")) != extractor:
                continue
            total += 1
            if d.get("status") == "error" and "429" in str(d.get("error")):
                failed += 1
    return failed, total


def finish(job: Job, log_text: str, returncode: int, commit: str, started: str) -> dict:
    """Find the run folder, stamp the summary, copy results; returns the manifest record."""
    found = RUN_DIR_RE.findall(log_text)
    run_dir = Path(found[-1]) if found else None
    if run_dir is not None and not run_dir.is_absolute():
        run_dir = PROJECT_ROOT / run_dir
    rec = {"key": job.key, "phase": job.phase, "system": job.system, "report_id": job.report_id,
           "rep": job.rep, "seed": job.seed, "returncode": returncode, "started": started,
           "finished": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "commit": commit, "protocol": PROTOCOL,
           "run_dir": str(run_dir) if run_dir else None, "summary_file": job.summary_name,
           "summary_ok": False}
    if run_dir is None or not (run_dir / job.summary_name).exists():
        return rec
    path = run_dir / job.summary_name
    data = json.loads(path.read_text())
    stamp = {"commit": commit, "protocol": PROTOCOL, "job": job.key}
    if job.phase == "clean":
        data.update(stamp)
    else:
        data["settings"].update(stamp)
    path.write_text(json.dumps(data, indent=2))
    failed, total = rate_limit_failures(run_dir.name)
    rec.update(summary_ok=True, rate_limited_calls=failed, extractor_calls=total)
    dest = OUT / "runs" / job.key
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("summary.json", "score.json", "perturb.json", "record.json"):
        if (run_dir / name).exists():
            shutil.copy2(run_dir / name, dest / name)
    return rec


# --------------------------------------------------------------------------
# Scheduler
# --------------------------------------------------------------------------


def run_queue(queue: list[Job], workers: int, commit: str) -> int:
    """Run the jobs, at most `workers` at a time; returns the number that failed."""
    LOGS.mkdir(parents=True, exist_ok=True)
    running: list[tuple[Job, subprocess.Popen, Path, str]] = []
    failed, stop, last_launch = 0, False, 0.0
    pending = list(queue)
    while pending or running:
        for item in list(running):
            job, proc, log_path, started = item
            if proc.poll() is None:
                continue
            running.remove(item)
            rec = finish(job, log_path.read_text(errors="replace"), proc.returncode, commit, started)
            append_manifest(rec)
            if not rec["summary_ok"]:
                failed += 1
                print(f"FAILED  {job.key} (exit {proc.returncode}); see {log_path}", flush=True)
                continue
            print(f"done    {job.key} -> {Path(rec['run_dir']).name}"
                  f"{'  [' + str(rec['rate_limited_calls']) + ' calls lost to 429]' if rec['rate_limited_calls'] else ''}",
                  flush=True)
            if rec["rate_limited_calls"] and workers > 1:
                workers = 1
                print("rate limit: running the rest of the queue one job at a time", flush=True)
            if rec["extractor_calls"] and rec["rate_limited_calls"] > rec["extractor_calls"] / 2:
                stop = True
                print("rate limit: more than half the extractor calls failed; stopping the queue "
                      "(the free model's quota is probably used up)", flush=True)
        done = load_done()
        while pending and not stop and len(running) < workers:
            job = pending[0]
            if job.needs and job.needs not in done:
                if any(r[0].key == job.needs for r in running):
                    break  # wait for the clean run it corrupts
                pending.pop(0)
                failed += 1
                print(f"SKIPPED {job.key}: needs {job.needs}, which has no summary", flush=True)
                continue
            wait = LAUNCH_GAP_S - (time.time() - last_launch)
            if wait > 0:
                time.sleep(wait)
            pending.pop(0)
            log_path = LOGS / (job.key.replace("/", "__") + ".log")
            started = datetime.now(timezone.utc).isoformat(timespec="seconds")
            proc = subprocess.Popen(command(job, done), cwd=PROJECT_ROOT, stdout=log_path.open("w"),
                                    stderr=subprocess.STDOUT)
            last_launch = time.time()
            running.append((job, proc, log_path, started))
            print(f"start   {job.key}", flush=True)
        if stop and not running:
            break
        time.sleep(5)
    if stop:
        print(f"stopped with {len(pending)} jobs not started", flush=True)
    return failed + (len(pending) if stop else 0)


def main() -> int:
    p = argparse.ArgumentParser(description="Final test-set evaluation (resumable).")
    p.add_argument("--phase", choices=["clean", "inject", "all"], required=True)
    p.add_argument("--workers", type=int, default=2, help="jobs at once (default 2)")
    p.add_argument("--dry-run", action="store_true", help="list the jobs, run nothing")
    p.add_argument("--systems", help="comma-separated systems to run (default: all of the phase)")
    p.add_argument("--invalidate", metavar="KEY", help="mark a finished job as affected by a crash fix")
    p.add_argument("--reason", help="why --invalidate (the findings entry)")
    args = p.parse_args()

    if args.invalidate:
        if not args.reason:
            raise SystemExit("--invalidate needs --reason")
        if args.invalidate not in load_done():
            raise SystemExit(f"{args.invalidate} is not a finished job")
        append_manifest({"key": args.invalidate, "invalidated": args.reason,
                         "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "commit": git_commit()})
        print(f"invalidated {args.invalidate}; the next start runs it again")
        return 0

    jobs = jobs_for(args.phase)
    if args.systems:
        wanted = set(args.systems.split(","))
        unknown = wanted - {j.system for j in jobs_for("all")}
        if unknown:
            raise SystemExit(f"unknown systems: {sorted(unknown)}")
        jobs = [j for j in jobs if j.system in wanted]
    done = load_done()
    todo = [j for j in jobs if j.key not in done]
    print(f"{args.phase}: {len(jobs)} jobs, {len(jobs) - len(todo)} already done, {len(todo)} to run")
    if args.dry_run:
        for j in todo:
            print(f"  {j.key}")
        return 0
    commit = preflight()
    print(f"commit {commit}, protocol {PROTOCOL}, workers {args.workers}", flush=True)
    failed = run_queue(todo, args.workers, commit)
    left = [j.key for j in jobs if j.key not in load_done()]
    print(f"finished: {len(jobs) - len(left)} of {len(jobs)} jobs have a summary; "
          f"{failed} failed or not started", flush=True)
    return 0 if not left else 1


if __name__ == "__main__":
    sys.exit(main())
