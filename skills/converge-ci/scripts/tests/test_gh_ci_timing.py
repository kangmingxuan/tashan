"""Offline tests for the timing CLI, with synthetic GitHub CLI responses."""

import contextlib
import io
import json
import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


SCRIPT = Path(__file__).resolve().parents[1] / "gh_ci_timing.py"


def timestamp(second):
    return f"2026-12-22T00:00:{second:02d}Z"


def run(run_id, *, workflow_id=10, event="push", status="completed", conclusion="success",
        attempt=1):
    return {
        "databaseId": run_id, "workflowDatabaseId": workflow_id, "workflowName": "CI",
        "event": event, "headBranch": "main", "headSha": "abc",
        "createdAt": timestamp(run_id % 60), "status": status,
        "conclusion": conclusion, "attempt": attempt,
    }


def step(name, *, number=1, conclusion="success", end=10):
    return {
        "name": name, "number": number, "conclusion": conclusion,
        "started_at": timestamp(5), "completed_at": timestamp(end) if end is not None else None,
    }


def job(name, *, end=12, conclusion="success", runner="runner", steps=()):
    return {
        "name": name, "conclusion": conclusion, "runner_name": runner, "steps": list(steps),
        "created_at": timestamp(0), "started_at": timestamp(5),
        "completed_at": timestamp(end) if end is not None else None,
    }


class FakeGh:
    def __init__(self, runs, jobs=None, *, omitted_by_status=()):
        self.runs = runs
        self.jobs = jobs or {}
        self.omitted_by_status = omitted_by_status
        self.run_calls = []
        self.job_calls = []

    def __call__(self, command, *, capture_output, encoding):
        args = command[1:]
        if command[0] != "gh" or encoding != "utf-8":
            raise AssertionError(command)
        if args[:2] == ["run", "list"]:
            self.run_calls.append(args)
            limit = int(args[args.index("--limit") + 1])
            fields = args[args.index("--json") + 1].split(",")
            runs = self.runs
            if "--status" in args:
                runs = [r for r in runs if r["status"] == "completed"
                        and r["databaseId"] not in self.omitted_by_status]
            data = [{k: r[k] for k in fields} for r in runs[:limit]]
        elif args[0] == "api":
            endpoint = urlsplit(args[1])
            _, run_id, _, attempt, _ = endpoint.path.rsplit("/", 4)
            page = int(parse_qs(endpoint.query)["page"][0])
            per_page = int(parse_qs(endpoint.query)["per_page"][0])
            run_id, attempt = int(run_id), int(attempt)
            self.job_calls.append((run_id, attempt, page))
            jobs = self.jobs.get((run_id, attempt), [])
            data = {"total_count": len(jobs), "jobs": jobs[(page - 1) * per_page:page * per_page]}
        else:
            raise AssertionError(command)
        return subprocess.CompletedProcess(command, 0, json.dumps(data), "")


class TimingCliTests(unittest.TestCase):
    def invoke(self, gh, *args):
        output = io.StringIO()
        with (patch.object(sys, "argv", [str(SCRIPT), *args]),
              patch("subprocess.run", side_effect=gh), contextlib.redirect_stdout(output)):
            runpy.run_path(str(SCRIPT), run_name="__main__")
        return output.getvalue()

    def analyze(self, gh, *args):
        return json.loads(self.invoke(gh, *args))

    def test_completed_limit_fills_past_active_runs_without_status_filter(self):
        gh = FakeGh(
            [run(4, status="in_progress", conclusion=""), run(3), run(2),
             run(1, status="queued", conclusion="")],
            omitted_by_status=(2,),
        )
        result = self.analyze(gh, "--limit", "2", "--repo", "owner/repo",
                              "--workflow", "ci.yml", "--branch", "main", "--event", "push",
                              "--created", ">=2026-12-22")
        self.assertEqual(result["outcomes"]["completed_runs"], 2)
        self.assertEqual(result["outcomes"]["non_completed_runs_listed"], 2)
        self.assertEqual(sorted(gh.job_calls), [(2, 1, 1), (3, 1, 1)])
        self.assertGreater(len(gh.run_calls), 1)
        for call in gh.run_calls:
            self.assertNotIn("--status", call)
            for flag, value in {
                "--repo": "owner/repo", "--workflow": "ci.yml", "--branch": "main",
                "--event": "push", "--created": ">=2026-12-22",
            }.items():
                self.assertEqual(call[call.index(flag) + 1], value)

    def test_incomplete_job_list_stops(self):
        gh = FakeGh([run(1)], {(1, 1): [job("linux")]})

        def truncated(command, **kwargs):
            proc = gh(command, **kwargs)
            if command[1] == "api":
                proc.stdout = json.dumps({**json.loads(proc.stdout), "total_count": 2})
            return proc

        with self.assertRaises(SystemExit) as stopped:
            self.analyze(truncated)
        self.assertIn("1 of 2 jobs for run 1", str(stopped.exception.code))

    def test_run_with_duplicate_job_names_is_not_timed(self):
        gh = FakeGh([run(1), run(2)], {(1, 1): [job("build")], (2, 1): [job("build"), job("build")]})
        result = self.analyze(gh)
        self.assertEqual(result["timing_excluded_runs"], {"duplicate job names": 1})
        self.assertEqual([r["run_id"] for r in result["cohorts"][0]["runs"]], [1])

    def test_cancelled_job_with_steps_is_not_unassigned(self):
        jobs = [job("ran", conclusion="cancelled", runner="", steps=[step("setup")]),
                job("queued", conclusion="cancelled", runner="")]
        gh = FakeGh([run(1, conclusion="cancelled"), run(2)], {(1, 1): jobs, (2, 1): [job("linux")]})
        notable, = self.analyze(gh)["outcomes"]["notable_runs"]
        self.assertEqual(notable["attempts"][0]["cancelled_unassigned_jobs"], ["queued"])

    def test_last_finish_ties_and_all_jobs_excluded(self):
        gh = FakeGh([run(1)], {(1, 1): [job("linux"), job("mac"), job("gate", end=15)]})
        cohort, = self.analyze(gh, "--exclude-job", "gate")["cohorts"]
        self.assertEqual(cohort["finished_last"], {"linux": 1, "mac": 1})
        self.assertEqual(cohort["runs"][0]["last_jobs"], ["linux", "mac"])
        md = self.invoke(gh, "--exclude-job", "gate", "--format", "md")
        self.assertIn("sum to more than the number of runs", md)
        excluded, = self.analyze(gh, "--exclude-job", "linux", "--exclude-job", "mac",
                                 "--exclude-job", "gate")["cohorts"]
        self.assertEqual(excluded["finished_last"], {})
        self.assertEqual(excluded["runs"][0]["last_jobs"], [])

    def test_cohorts_use_workflow_event_and_jobs_and_show_step_changes(self):
        jobs = {
            (1, 1): [job("test", steps=[step("check", number=2), step("setup")])],
            (2, 1): [job("test", steps=[step("setup"), step("check", number=3),
                                       step("optional", number=2, conclusion="skipped")])],
            (3, 1): [job("test", steps=[step("setup"), step("new check", number=2)])],
            (4, 1): [job("test")],
            (5, 1): [job("test")],
            (6, 1): [job("lint")],
        }
        gh = FakeGh([run(6), run(5, workflow_id=20), run(4, event="pull_request"),
                     run(3), run(2), run(1)], jobs)
        result = self.analyze(gh)
        self.assertEqual(len(result["cohorts"]), 4)
        cohort = result["cohorts"][0]
        self.assertEqual((cohort["workflow"], cohort["workflow_id"], cohort["event"],
                          cohort["job_set"]), ("CI", 10, "push", ["test"]))
        self.assertEqual([r["run_id"] for r in cohort["runs"]], [3, 2, 1])
        signatures = {tuple(s["jobs"][0]["steps"]): s for s in cohort["step_signatures"]}
        self.assertEqual(set(signatures), {("setup", "check"), ("setup", "new check")})
        original = signatures[("setup", "check")]
        changed = signatures[("setup", "new check")]
        self.assertEqual((original["run_count"], original["created_at_from"],
                          original["created_at_to"]), (2, timestamp(1), timestamp(2)))
        self.assertEqual((changed["run_count"], changed["created_at_from"],
                          changed["created_at_to"]), (1, timestamp(3), timestamp(3)))
        md = self.invoke(gh, "--format", "md")
        self.assertIn("setup → new check", md)
        self.assertIn(timestamp(3), md)

    def test_outcomes_report_ids_and_classify_jobs_for_every_attempt(self):
        gh = FakeGh([run(3, attempt=2), run(2, conclusion="failure", event="pull_request"), run(1)],
                    {(3, 1): [job("mac", conclusion="cancelled", runner=""),
                              job("linux", conclusion="failure")],
                     (3, 2): [job("mac")],
                     (2, 1): [job("windows", conclusion="failure"),
                              job("never ran", conclusion="failure", runner=""),
                              job("stopped", conclusion="cancelled")],
                     (1, 1): [job("linux")]})
        outcomes = self.analyze(gh)["outcomes"]
        self.assertEqual(sorted(gh.job_calls), [(1, 1, 1), (2, 1, 1), (3, 1, 1), (3, 2, 1)])
        self.assertEqual(outcomes["by_conclusion"], {"success": 2, "failure": 1})
        rerun, failure = outcomes["notable_runs"]
        self.assertEqual((rerun["run_id"], rerun["workflow"], rerun["event"],
                          rerun["conclusion"], rerun["attempt_count"]), (3, "CI", "push", "success", 2))
        self.assertEqual((failure["run_id"], failure["event"], failure["conclusion"],
                          failure["attempt_count"]), (2, "pull_request", "failure", 1))
        self.assertEqual(rerun["attempts"], [
            {"attempt": 1, "cancelled_unassigned_count": 1, "cancelled_unassigned_jobs": ["mac"],
             "failed_on_runner_count": 1, "failed_on_runner_jobs": ["linux"]},
            {"attempt": 2, "cancelled_unassigned_count": 0, "cancelled_unassigned_jobs": [],
             "failed_on_runner_count": 0, "failed_on_runner_jobs": []},
        ])
        self.assertEqual(failure["attempts"][0]["failed_on_runner_jobs"], ["windows"])
        self.assertEqual(failure["attempts"][0]["cancelled_unassigned_count"], 0)
        md = self.invoke(gh, "--format", "md")
        self.assertIn("| 3 | CI | push | success | 1/2 | 1 | mac | 1 | linux |", md)

    def test_markdown_keeps_half_second_median(self):
        gh = FakeGh([run(2), run(1)], {(2, 1): [job("test", end=13)], (1, 1): [job("test")]})
        md = self.invoke(gh, "--format", "md")
        self.assertIn("| wall_from_first_job_s | 2 | 12 | 12.5 | 13 | 13 |", md)

    def test_timing_uses_only_successful_runs_without_reruns(self):
        gh = FakeGh([run(3, attempt=2), run(2, conclusion="failure"), run(1)],
                    {(3, 1): [job("test", end=45)], (3, 2): [job("test", end=40)],
                     (2, 1): [job("test", end=30)], (1, 1): [job("test")]})
        result = self.analyze(gh)
        cohort, = result["cohorts"]
        self.assertEqual([r["run_id"] for r in cohort["runs"]], [1])
        self.assertEqual(cohort["jobs"]["test"]["duration_s"]["p50"], 7)
        self.assertEqual(result["timing_excluded_runs"], {"latest attempt > 1": 1, "not success": 1})

    def test_missing_and_reversed_job_and_step_times(self):
        gh = FakeGh([run(3), run(2), run(1)], {
            (3, 1): [job("test", end=None)],
            (2, 1): [job("test", end=4)],
            (1, 1): [job("test", steps=[step("valid"), step("missing", end=None),
                                       step("reversed", end=4)])],
        })
        result = self.analyze(gh)
        self.assertEqual(result["timing_excluded_runs"],
                         {"missing job timestamps": 1, "reversed job timestamps": 1})
        cohort, = result["cohorts"]
        self.assertEqual(cohort["excluded_intervals"], 2)
        self.assertEqual([s["step"] for s in cohort["steps"]], ["valid"])

    def test_job_pages_are_combined(self):
        jobs = [job(f"test-{i}", end=10) for i in range(100)] + [job("last")]
        gh = FakeGh([run(1)], {(1, 1): jobs})
        cohort, = self.analyze(gh)["cohorts"]
        self.assertEqual(gh.job_calls, [(1, 1, 1), (1, 1, 2)])
        self.assertEqual(len(cohort["job_set"]), 101)
        self.assertEqual(cohort["finished_last"], {"last": 1})

    def test_gh_failure_reports_command_and_stderr(self):
        def gh(command, **kwargs):
            if command[1] == "api":
                return subprocess.CompletedProcess(command, 3, "", "HTTP 500")
            return FakeGh([run(1)])(command, **kwargs)

        with self.assertRaisesRegex(SystemExit, r"gh api .* failed \(3\): HTTP 500"):
            self.invoke(gh)

    def test_invalid_json_reports_command(self):
        def gh(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, "<html>", "")

        with self.assertRaisesRegex(SystemExit, "gh run list .* returned invalid JSON"):
            self.invoke(gh)

    def test_percentiles_use_median_and_nearest_rank_p90(self):
        runs = [run(i) for i in range(1, 11)]
        jobs = {(i, 1): [job("test", end=10 + i)] for i in range(1, 11)}
        cohort, = self.analyze(FakeGh(runs, jobs))["cohorts"]
        self.assertEqual(cohort["jobs"]["test"]["duration_s"],
                         {"n": 10, "min": 6, "p50": 10.5, "p90": 14, "max": 15})

    def test_markdown_escapes_table_delimiters_and_line_breaks(self):
        gh = FakeGh([run(1)], {(1, 1): [job("linux|mac\narm", steps=[step("Run | tests\nnow")])]})
        md = self.invoke(gh, "--format", "md")
        self.assertIn(r"| linux\|mac arm | 1 | Run \| tests now | 1 | 5 | 5 | 5 | 1 |", md)

    def test_steps_name_the_run_with_the_maximum(self):
        gh = FakeGh([run(3), run(2), run(1)], {
            (i, 1): [job("test", end=50, steps=[step("install", end=end)])]
            for i, end in ((3, 10), (2, 45), (1, 11))})
        row, = self.analyze(gh)["cohorts"][0]["steps"]
        self.assertEqual((row["p50"], row["max"], row["max_run_id"]), (6, 40, 2))

    def test_markdown_is_utf8_on_a_legacy_stream(self):
        gh = FakeGh([run(1)], {(1, 1): [job("测试", steps=[step("a"), step("b", number=2)])]})
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252")
        with (patch.object(sys, "argv", [str(SCRIPT), "--format", "md"]),
              patch("subprocess.run", side_effect=gh), contextlib.redirect_stdout(stream)):
            runpy.run_path(str(SCRIPT), run_name="__main__")
            stream.flush()
        self.assertIn("测试: a → b", raw.getvalue().decode("utf-8"))

    def test_missing_gh_stops_with_a_short_error(self):
        with self.assertRaisesRegex(SystemExit, "gh not found"):
            self.invoke(FileNotFoundError("gh"))


if __name__ == "__main__":
    unittest.main()
