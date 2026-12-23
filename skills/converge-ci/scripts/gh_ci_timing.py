#!/usr/bin/env python3
"""Summarize GitHub Actions run timing for converge-ci.

Read-only. Calls `gh run list` and the workflow-run attempt jobs REST endpoint through `gh api`.

- Runs: lists without a status filter and selects up to --limit completed runs locally.
- Outcomes: counts conclusions and reruns. Lists non-successful and rerun outcomes by
  run ID. Reports unassigned cancellations and failures on a runner for each attempt.
- Timing: uses successful runs with exactly one attempt. Groups by workflow, event, and
  the set of executed jobs. Reports step-name signatures and their run creation ranges
  within each cohort.
- Per cohort: run wall clock, rounded runner-minute estimate, per-job queue/duration/offsets,
  how often each job finished last (including ties), and per-step durations with the run
  that produced each maximum. Pass
  --exclude-job to omit a final aggregator (such as a gate job) from the last-finisher count.

For a host other than github.com, set GH_HOST. The caller classifies steps as setup or execution.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime


def gh_json(args: list[str]):
    try:
        proc = subprocess.run(["gh", *args], capture_output=True, encoding="utf-8")
    except FileNotFoundError:
        sys.exit("error: gh not found; install the GitHub CLI and run gh auth login")
    if proc.returncode != 0:
        sys.exit(f"error: gh {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        sys.exit(f"error: gh {' '.join(args)} returned invalid JSON: {exc}")


def ts(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def interval(start: datetime | None, end: datetime | None) -> float | None:
    """Return end - start in seconds, or None if a bound is missing or the interval is negative."""
    if start is None or end is None:
        return None
    d = (end - start).total_seconds()
    return d if d >= 0 else None


def nearest_rank(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[max(1, math.ceil(q * len(ordered))) - 1]


def summarize(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "min": None, "p50": None, "p90": None, "max": None}
    return {
        "n": len(values),
        "min": min(values),
        "p50": statistics.median(values),
        "p90": nearest_rank(values, 0.90),
        "max": max(values),
    }


def list_runs(args) -> tuple[list[dict], int]:
    cmd = ["run", "list", "--all", "--json",
           "databaseId,workflowDatabaseId,workflowName,event,headBranch,headSha,createdAt,status,conclusion,attempt"]
    for flag in ("workflow", "branch", "event", "created"):
        value = getattr(args, flag)
        if value:
            cmd += [f"--{flag}", value]
    if args.repo:
        cmd += ["--repo", args.repo]
    fetch_limit = args.limit
    while True:
        listed = gh_json([*cmd, "--limit", str(fetch_limit)])
        completed = [run for run in listed if run["status"] == "completed"]
        if len(completed) >= args.limit or len(listed) < fetch_limit:
            return completed[:args.limit], len(listed) - len(completed)
        # gh paginates internally. Extend the listing when active runs take up slots.
        fetch_limit *= 2


def fetch_attempt_jobs(repo_path: str, run_id: int, attempt: int) -> list[dict]:
    jobs: list[dict] = []
    page = 1
    while True:
        data = gh_json(["api", f"{repo_path}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page={page}"])
        batch = data.get("jobs") or []
        jobs.extend(batch)
        if len(jobs) >= data["total_count"]:
            return jobs
        if not batch:
            sys.exit(f"error: GitHub returned {len(jobs)} of {data['total_count']} jobs for run {run_id}, attempt {attempt}")
        page += 1


def ran_on_runner(job: dict) -> bool:
    """A job cancelled while queued has no runner and no steps; it consumed no runner time."""
    return bool(job.get("runner_name")) or bool(job.get("steps"))


def attempt_outcome(attempt: int, jobs: list[dict]) -> dict:
    cancelled_unassigned = sorted(j["name"] for j in jobs
                         if j.get("conclusion") == "cancelled" and not ran_on_runner(j))
    failed = sorted(j["name"] for j in jobs
                    if j.get("conclusion") == "failure" and ran_on_runner(j))
    return {
        "attempt": attempt,
        "cancelled_unassigned_count": len(cancelled_unassigned),
        "cancelled_unassigned_jobs": cancelled_unassigned,
        "failed_on_runner_count": len(failed),
        "failed_on_runner_jobs": failed,
    }


def analyze(args) -> dict:
    if args.repo and args.repo.count("/") != 1:
        sys.exit("error: --repo takes OWNER/REPO; set GH_HOST for another host")
    repo_path = f"repos/{args.repo}" if args.repo else "repos/{owner}/{repo}"

    runs, non_completed = list_runs(args)
    if not runs:
        sys.exit(f"error: no completed runs matched the filters ({non_completed} non-completed runs listed)")

    outcomes = Counter()
    reruns = 0
    notable = []
    excluded = Counter()
    cohorts: dict[tuple[int, str, tuple[str, ...]], dict] = {}

    def fetch_run_jobs(run):
        return [fetch_attempt_jobs(repo_path, run["databaseId"], attempt)
                for attempt in range(1, (run.get("attempt") or 1) + 1)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(fetch_run_jobs, runs))

    for run, attempts in zip(runs, fetched):
        conclusion = run.get("conclusion") or "unknown"
        outcomes[conclusion] += 1
        attempt_count = len(attempts)
        if attempt_count > 1:
            reruns += 1
        workflow = run["workflowName"]
        workflow_id = run["workflowDatabaseId"]
        if conclusion != "success" or attempt_count > 1:
            notable.append({
                "run_id": run["databaseId"], "workflow": workflow, "workflow_id": workflow_id,
                "event": run["event"], "conclusion": conclusion, "attempt_count": attempt_count,
                "attempts": [attempt_outcome(i, jobs) for i, jobs in enumerate(attempts, 1)],
            })
            excluded["not success" if conclusion != "success" else "latest attempt > 1"] += 1
            continue

        all_jobs, = attempts
        run_created = ts(run.get("createdAt"))
        jobs = [j for j in all_jobs
                if j.get("conclusion") not in ("skipped", None) and ran_on_runner(j)]
        timed = [j for j in jobs if ts(j.get("created_at")) and ts(j.get("started_at")) and ts(j.get("completed_at"))]
        if not jobs:
            excluded["no executed jobs"] += 1
            continue
        if len({j["name"] for j in jobs}) != len(jobs):
            excluded["duplicate job names"] += 1
            continue
        if len(timed) != len(jobs):
            excluded["missing job timestamps"] += 1
            continue
        if any(interval(ts(j["created_at"]), ts(j["started_at"])) is None
               or interval(ts(j["started_at"]), ts(j["completed_at"])) is None for j in jobs):
            excluded["reversed job timestamps"] += 1
            continue

        job_set = tuple(sorted({j["name"] for j in jobs}))
        c = cohorts.setdefault((workflow_id, run["event"], job_set), {
            "workflow": workflow, "runs": [], "jobs": defaultdict(lambda: defaultdict(list)),
            "last": Counter(), "steps": defaultdict(list), "step_signatures": defaultdict(list),
            "bad_intervals": 0,
        })
        first_job = min(ts(j["created_at"]) for j in jobs)
        last_end = max(ts(j["completed_at"]) for j in jobs)
        ranked = [j for j in jobs if j["name"] not in args.exclude_job]
        last_ranked_end = max((ts(j["completed_at"]) for j in ranked), default=None)
        last_jobs = sorted(j["name"] for j in ranked if ts(j["completed_at"]) == last_ranked_end)
        c["last"].update(last_jobs)
        runner_min = 0
        step_signature = []
        for job in jobs:
            name = job["name"]
            created, started, completed = ts(job["created_at"]), ts(job["started_at"]), ts(job["completed_at"])
            values = {
                "queue_s": interval(created, started),
                "duration_s": interval(started, completed),
                "start_offset_s": interval(first_job, started),
                "end_offset_s": interval(first_job, completed),
            }
            for metric, value in values.items():
                if value is None:
                    c["bad_intervals"] += 1
                else:
                    c["jobs"][name][metric].append(value)
            if values["duration_s"] is not None:
                runner_min += max(1, math.ceil(values["duration_s"] / 60))
            steps = sorted((s for s in job.get("steps") or [] if s.get("conclusion") != "skipped"),
                           key=lambda s: s.get("number") or 0)
            step_signature.append((name, tuple(s["name"] for s in steps)))
            for step in steps:
                d = interval(ts(step.get("started_at")), ts(step.get("completed_at")))
                if d is None:
                    c["bad_intervals"] += 1
                    continue
                key = (name, step.get("number") or 0, step["name"])
                c["steps"][key].append((d, run["databaseId"]))
        c["step_signatures"][tuple(sorted(step_signature))].append(run.get("createdAt"))
        c["runs"].append({
            "run_id": run["databaseId"],
            "event": run["event"],
            "branch": run["headBranch"],
            "head_sha": run.get("headSha"),
            "wall_from_run_created_s": interval(run_created, last_end),
            "wall_from_first_job_s": interval(first_job, last_end),
            "runner_min_estimate": runner_min,
            "last_jobs": last_jobs,
        })

    cohort_out = []
    for (workflow_id, event, job_set), c in sorted(cohorts.items(), key=lambda kv: -len(kv[1]["runs"])):
        step_signatures = []
        for signature, created in c["step_signatures"].items():
            dates = [date for date in created if date]
            step_signatures.append({
                "jobs": [{"job": name, "steps": list(steps)} for name, steps in signature],
                "run_count": len(created),
                "created_at_from": min(dates, default=None),
                "created_at_to": max(dates, default=None),
            })
        cohort_out.append({
            "workflow": c["workflow"],
            "workflow_id": workflow_id,
            "event": event,
            "job_set": list(job_set),
            "step_signatures": step_signatures,
            "runs": c["runs"],
            "summary": {
                "wall_from_run_created_s": summarize([r["wall_from_run_created_s"] for r in c["runs"] if r["wall_from_run_created_s"] is not None]),
                "wall_from_first_job_s": summarize([r["wall_from_first_job_s"] for r in c["runs"] if r["wall_from_first_job_s"] is not None]),
                "runner_min_estimate": summarize([float(r["runner_min_estimate"]) for r in c["runs"]]),
            },
            "finished_last": dict(c["last"].most_common()),
            "jobs": {name: {m: summarize(v) for m, v in metrics.items()} for name, metrics in sorted(c["jobs"].items())},
            "steps": [{"job": j, "number": n, "step": s, **summarize([d for d, _ in v]), "max_run_id": max(v)[1]} for (j, n, s), v in sorted(c["steps"].items())],
            "excluded_intervals": c["bad_intervals"],
        })

    return {
        "filters": {k: getattr(args, k) for k in ("repo", "workflow", "branch", "event", "created", "limit", "exclude_job")},
        "outcomes": {
            "completed_runs": len(runs), "non_completed_runs_listed": non_completed,
            "by_conclusion": dict(outcomes), "runs_with_reruns": reruns, "notable_runs": notable,
        },
        "timing_excluded_runs": dict(excluded),
        "cohorts": cohort_out,
        "notes": [
            "Timing uses successful runs whose latest attempt is attempt 1, so partial reruns cannot mix attempts. Check earlier attempts before you call a rerun flaky.",
            "Runs are listed without a status filter. Outcome and timing counts use only completed runs up to the requested limit.",
            "finished_last ignores jobs passed with --exclude-job. If every job is excluded, the run has no last job. Ties can make the counts sum to more than the number of runs.",
            "Step signatures use ordered non-skipped step names per job. Date ranges use run creation times.",
            "The no-runner count covers cancelled jobs with no runner name and no steps. In a run whose conclusion is cancelled, a newer push or a person usually cancelled them. In a run whose conclusion is failure, suspect that GitHub assigned no runner. Failure counts cover failed jobs with a runner name or step records. Each attempt uses the jobs that GitHub returned for that attempt.",
            "wall_from_run_created_s starts at run creation; wall_from_first_job_s starts at the first job creation. Neither includes the time before the push created the run.",
            "runner_min_estimate rounds each executed job up to whole minutes. Jobs cancelled before a runner picked them up are excluded. Actual charges depend on runner SKU, repository visibility, and plan.",
            "Invalid job timestamps exclude the whole run from timing. Invalid step intervals are counted in excluded_intervals.",
        ],
    }


def fmt(value) -> str:
    return "-" if value is None else str(value).removesuffix(".0")


def cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def to_markdown(result: dict) -> str:
    o = result["outcomes"]
    out = ["## Outcomes", "",
           f"Completed runs: {o['completed_runs']}. Runs with reruns: {o['runs_with_reruns']}. "
           f"Non-completed runs listed: {o['non_completed_runs_listed']}.", "",
           "| Conclusion | Runs |", "|---|---|"]
    out += [f"| {cell(k)} | {v} |" for k, v in sorted(o["by_conclusion"].items())]
    if o["notable_runs"]:
        out += ["", "| Run ID | Workflow | Event | Conclusion | Attempt | Cancelled, no runner | Jobs | Failed on runner | Jobs |",
                "|---|---|---|---|---|---|---|---|---|"]
        for run in o["notable_runs"]:
            workflow = cell(run["workflow"]) or str(run["workflow_id"])
            for attempt in run["attempts"]:
                lost = ", ".join(cell(name) for name in attempt["cancelled_unassigned_jobs"]) or "-"
                failed = ", ".join(cell(name) for name in attempt["failed_on_runner_jobs"]) or "-"
                out.append(
                    f"| {run['run_id']} | {workflow} | {cell(run['event'])} | {cell(run['conclusion'])} "
                    f"| {attempt['attempt']}/{run['attempt_count']} | {attempt['cancelled_unassigned_count']} | {lost} "
                    f"| {attempt['failed_on_runner_count']} | {failed} |")
    if result["timing_excluded_runs"]:
        out += ["", "Excluded from timing: " + ", ".join(f"{k}: {v}" for k, v in result["timing_excluded_runs"].items()) + "."]
    for i, c in enumerate(result["cohorts"], 1):
        out += ["", f"## Cohort {i}: {len(c['runs'])} runs, {len(c['job_set'])} jobs", "",
                f"Workflow: {cell(c['workflow'])} (ID {c['workflow_id']}). Event: {cell(c['event'])}.",
                "Jobs: " + ", ".join(cell(j) for j in c["job_set"]), "",
                "| Step-name signature by job | Runs | First run created | Last run created |",
                "|---|---|---|---|"]
        for signature in c["step_signatures"]:
            names = "<br>".join(f"{cell(row['job'])}: " + (" → ".join(map(cell, row["steps"])) or "-")
                                for row in signature["jobs"])
            out.append(f"| {names} | {signature['run_count']} | {signature['created_at_from'] or '-'} "
                       f"| {signature['created_at_to'] or '-'} |")
        out += ["",
                "| Metric | n | min | p50 | p90 | max |", "|---|---|---|---|---|---|"]
        for metric, s in c["summary"].items():
            out.append(f"| {metric} | {s['n']} | {fmt(s['min'])} | {fmt(s['p50'])} | {fmt(s['p90'])} | {fmt(s['max'])} |")
        last = ", ".join(f"{cell(k)} ({v})" for k, v in c["finished_last"].items()) or "none"
        out += ["", "Finished last: " + last, "",
                "| Job | n | queue p50/p90 | duration p50/p90 | start offset p50 | end offset p50/p90 |",
                "|---|---|---|---|---|---|"]
        for name, m in c["jobs"].items():
            def get(metric, key):
                return m.get(metric, {}).get(key)
            out.append(
                f"| {cell(name)} | {get('duration_s', 'n') or 0} "
                f"| {fmt(get('queue_s', 'p50'))} / {fmt(get('queue_s', 'p90'))} "
                f"| {fmt(get('duration_s', 'p50'))} / {fmt(get('duration_s', 'p90'))} "
                f"| {fmt(get('start_offset_s', 'p50'))} "
                f"| {fmt(get('end_offset_s', 'p50'))} / {fmt(get('end_offset_s', 'p90'))} |")
        out += ["", "| Job | # | Step | n | p50 | p90 | max | Run with max |", "|---|---|---|---|---|---|---|---|"]
        for row in c["steps"]:
            out.append(f"| {cell(row['job'])} | {row['number']} | {cell(row['step'])} | {row['n']} | {fmt(row['p50'])} | {fmt(row['p90'])} "
                       f"| {fmt(row['max'])} | {row['max_run_id']} |")
        out += ["", "Runs: " + ", ".join(str(r["run_id"]) for r in c["runs"])]
        if c["excluded_intervals"]:
            out.append(f"Excluded intervals: {c['excluded_intervals']}")
    out += ["", "Notes:"] + [f"- {n}" for n in result["notes"]]
    return "\n".join(out) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", help="OWNER/REPO (default: the repository of the current directory)")
    p.add_argument("--workflow", help="workflow name or file")
    p.add_argument("--branch")
    p.add_argument("--event", help="for example pull_request or push")
    p.add_argument("--created", help='date filter passed to gh run list, for example ">=2026-12-01"')
    p.add_argument("--limit", type=int, default=50, help="completed runs to list (default: 50)")
    p.add_argument("--exclude-job", action="append", default=[], metavar="NAME",
                   help="job to ignore in the last-finisher count, such as a final gate (repeatable)")
    p.add_argument("--format", choices=("json", "md"), default="json")
    args = p.parse_args()
    if isinstance(sys.stdout, io.TextIOWrapper):
        # A redirected stream on Windows can use a legacy code page.
        sys.stdout.reconfigure(encoding="utf-8")
    result = analyze(args)
    print(json.dumps(result, indent=2) if args.format == "json" else to_markdown(result), end="")


if __name__ == "__main__":
    main()
