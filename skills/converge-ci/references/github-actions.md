# GitHub Actions Adapter

Use this adapter for repositories on github.com and GHE.com, including GitHub Enterprise Managed Users (EMU) organizations. Read the Enterprise Organizations section before Phase 3 when the repository belongs to an organization.

## Host and Data Classification

- Read the repository metadata: `gh repo view HOST/OWNER/REPO --json owner,visibility,isPrivate,isInOrganization,url`. Without the argument, `gh` uses the current directory or `GH_REPO`.
- EMU is an identity model. An EMU organization can be on github.com or on a GHE.com subdomain. The remote URL alone does not show whether a repository is personal or company-owned.
- For a GHE.com host, set `GH_HOST` for every `gh` command. Confirm that `gh repo view` returns the same repository as the remote URL.

## Inventory

Run these read-only commands from the target checkout. Replace `BRANCH` with each protected branch. URL-encode slashes in branch names.

- Workflows: `gh workflow list --all --limit 200 --json id,name,path,state`. If the list reaches the limit, raise it. A workflow with a `dynamic/` path is managed by GitHub and has no file in the repository, such as Copilot code review. Record it as advisory unless a rule requires it, and leave it out of the timing baseline.
- Branches and their protection flag: `gh api --paginate repos/{owner}/{repo}/branches --jq '.[] | {name, protected}'`. Check release branches that the docs name, even when they are unprotected.
- Repository security settings: `gh api repos/{owner}/{repo} --jq .security_and_analysis`.
- Active rules for a branch, including organization rulesets: `gh api --paginate repos/{owner}/{repo}/rules/branches/BRANCH`.
- Repository rulesets: `gh api --paginate "repos/{owner}/{repo}/rulesets?includes_parents=true"`.
- Classic branch protection: `gh api repos/{owner}/{repo}/branches/BRANCH/protection`. This endpoint needs admin access or the Administration read permission. Read the error message:
  - `Branch not protected` (404): classic protection is off. If the branch's `protected` flag is false and its active rules are empty, no check is required on that branch. Record this as a finding.
  - `Upgrade to GitHub Pro or make this repository public` (403): the plan has no protection for this private repository. If the `protected` flag is also false, nothing enforces the checks. Record this as a finding. The options are a paid plan or a manual rule, and the owner decides.
  - `Not Found` (404) or another 403: you may lack access. Read the summary that needs only read access: `gh api repos/{owner}/{repo}/branches/BRANCH --jq .protection`. It gives the classic required checks and the enforcement level. It does not include checks that rulesets require, so an empty list proves nothing until you also read the active rules. If both are empty, no check is required on that branch. Record reviews, bypass rights, and strict updates as unverified and ask the owner. If the summary is also unreadable, record the required checks as unverified.
- Actions policy: `gh api repos/{owner}/{repo}/actions/permissions`, `.../actions/permissions/selected-actions`, and `.../actions/permissions/workflow`. They show which actions are allowed, whether SHA pins are mandatory, and the default token permissions. Read them before you propose an action. The `selected-actions` endpoint applies only when `allowed_actions` is `selected`. Record missing security fields and unreadable policies as unverified.
- Recent runs: `gh run list --all --workflow FILE --limit 100 --json databaseId,event,headBranch,headSha,status,conclusion,attempt,createdAt`.
- Cache use: `gh api repos/{owner}/{repo}/actions/cache/usage` and `gh cache list --limit 100`.

For each workflow, record triggers, `concurrency`, `permissions`, jobs, `needs`, matrix legs, `if` conditions, reusable workflow calls, caches, artifacts, and every external action with its ref.

For each required check, record the exact name, the expected source app if set, and the producing workflow and job. Name formats:

- A matrix job produces one check per leg.
- A job in a called reusable workflow reports as `CALLER_JOB / CALLED_JOB`.
- A ruleset can require workflows to pass. Those workflows run regardless of their own event filters.

## Measurement

The measurement needs `gh` with a login for the target host (`gh auth status --hostname HOST`) and Python 3.9 or later. If one is missing, tell the user. Do not install it.

Run `scripts/gh_ci_timing.py` by its absolute path. Replace `SKILL_DIR` with the directory that contains this skill's `SKILL.md`. Run it from the target checkout so that `gh` resolves the target repository. Do not run a script from the project checkout during a read-only audit.

```bash
python3 -I "SKILL_DIR/scripts/gh_ci_timing.py" --workflow ci.yml --event pull_request --limit 50 --exclude-job ci-gate --format md
```

On Windows, use `python -I` in place of `python3 -I`. If `python` is not a working Python 3, use `py -3 -I`. Not every installation has the `py` launcher. The report is UTF-8.

- The script lists runs without a status filter, because GitHub's `status=completed` filter can omit completed runs.
- It times only successful runs that needed no rerun, so partial reruns do not mix timestamps from different attempts. It lists every failed, cancelled, or rerun run with its attempts. It only counts successful runs that it could not time. For each attempt, it counts the jobs that failed on a runner and the jobs that were cancelled without a runner. Read those attempts before you call a rerun flaky.
- It groups runs by workflow, event, and the set of jobs that ran. Compare a cohort only with the same cohort.
- A workflow edit can change the steps but keep the job set. Read the step-name signatures and their date ranges. If a cohort has more than one signature, use `--created` to measure each period separately. If the variants overlap in time, call the comparison inconclusive. Runs with different workflow inputs, or with a changed command under the same step name, can still share a cohort. Report that as a caveat.
- A workflow edit that adds or removes a step shifts step numbers. Combine the rows by name when you read the step table.
- For each step, it reports the maximum and the run that produced it. Use that run to investigate an outlier.
- It reports two wall-clock values: from run creation, and from the first job creation. Neither value includes the time before the push created the run.
- It counts, for each job, how often that job finished last. Ties count for every tied job. Pass `--exclude-job` for a final gate job so the count shows the real bottleneck. Then trace that job's `needs` chain in the workflow file.
- Rounded runner minutes are an estimate. Read actual charges from the billing usage report. Standard runners in public repositories are free.
- Classify steps yourself. Setup includes `Set up job`, container start, checkout, `setup-*` actions, cache restore and save, and tool installation. Execution is the step that runs the project's check.
- If non-required jobs finish after the required check, read the required check's end offset instead of the run wall clock. With several required checks in one workflow, take the latest end time in each run from the jobs endpoint. Offsets start at the first job creation, so add the delay after run creation when you compare them with that clock. Percentiles of separate jobs or steps cannot be added or compared to get this value.
- The script measures one workflow run at a time. When the required checks come from more than one workflow or from another service, measure the gate per revision:
  1. For each sampled head SHA, read `gh api --paginate "repos/{owner}/{repo}/commits/SHA/check-runs?per_page=100"` and `gh api "repos/{owner}/{repo}/commits/SHA/status"`.
  2. Match every required check by name and source app. Use only results of the same event.
  3. The gate time is the latest completion of all required checks minus the earliest creation of the workflow runs for that event.
  4. If a required result is missing, report the gate time of that revision as unknown. Do not use the time of one workflow in its place.
- To inspect failures and reruns:
  - Jobs of an attempt: `gh api --paginate "repos/{owner}/{repo}/actions/runs/RUN_ID/attempts/N/jobs?per_page=100"`.
  - Annotations of a job: `gh api --paginate repos/{owner}/{repo}/check-runs/JOB_ID/annotations`.
  - Log of a job, in any attempt: `gh api repos/{owner}/{repo}/actions/jobs/JOB_ID/logs`. Some gh versions need `--allow-escape-sequences`. Save the log to a temporary file. Print only the lines that you need. Remove control characters, secrets, and personal data from them first. Do the same for annotations.
  - Avoid `gh run view --log` and `--log-failed`. They keep a copy of the full run log in the gh cache directory. In a test on 2026-12-22, `--log` also returned the latest attempt for a job of an earlier attempt.
  - When a gate rejects cancelled jobs, a job cancelled in the queue makes the run's conclusion `failure`, not `cancelled`. Count queue cancellations from the jobs: conclusion `cancelled`, with no `runner_name` and no steps. A newer push also cancels queued jobs, so check the cause before you blame capacity.
  - A run with the conclusion `startup_failure` has no jobs. Check the workflow file at that commit and the Actions policy.
- Queue time is the observed wait from job creation to start. Before you attribute it to a concurrency limit, compare it with concurrent usage across all workflows. The macOS limit is shared by every workflow in the account.

## Triggers and Concurrency

- A `pull_request` run normally tests a merge commit. A `push` run for a branch update tests the branch head. Before you remove one of them, confirm that the other covers the same revisions and repositories. A common duplicate is `push` on all branches plus `pull_request` for the same repository.
- Read the current `concurrency` groups before you change them. Keep any serialization that releases, deployments, or migrations need.
- To cancel superseded pull request runs without cancelling anything else, use a group like this one. It needs a unique workflow `name:` in the repository, and group names are case-insensitive:

  ```yaml
  concurrency:
    group: ${{ github.event_name == 'pull_request' && format('{0}-pr-{1}', github.workflow, github.event.pull_request.number) || format('{0}-run-{1}', github.workflow, github.run_id) }}
    cancel-in-progress: ${{ github.event_name == 'pull_request' }}
  ```

- A shared group without cancellation still replaces a pending run with a newer one, unless the group sets `queue: max`. That setting holds up to 100 pending runs and cannot be combined with `cancel-in-progress: true`. Do not share a group between runs that must all complete.
- Do not apply this example to workflows that a ruleset requires, or to called reusable workflows, without reading their concurrency rules first.
- If the repository uses a merge queue, add the `merge_group` trigger to every workflow that produces a required check.

## Conditional Work and Required Checks

- Do not put a workflow-level `paths` or `paths-ignore` filter on a workflow that produces a required check. A workflow that does not start leaves its required check pending.
- Skip work inside the workflow instead:
  1. A selector job classifies the changed files and sets outputs.
  2. The selector selects every applicable job on `merge_group`, default-branch `push`, `schedule`, and `workflow_dispatch` events, and when it cannot get the complete change list.
  3. For a pull request, the selector compares the merge commit that the run tests with its first parent, or the head with the merge base. A comparison of the two branch tips can miss a change. For a push, it compares the before and after revisions. It counts both the old and new path of a renamed file.
  4. Conditional jobs use `if:` on the selector outputs.
  5. One gate job aggregates the conditional jobs and becomes their required check.
- The changed-file list must be complete. The pull request files API returns at most 3,000 files. A local `git diff` needs both commits in the checkout. When the list may be incomplete, select every job.
- A skipped job satisfies a required check, and a skipped matrix job does not expand into its legs. A dependent job sees the skipped job's result as `skipped`. So the gate must compare every result with the selector's decision. Keep it free of checkout and network calls:

  ```yaml
  ci-gate:
    needs: [changes, lint, test]
    if: always()
    runs-on: ubuntu-latest
    timeout-minutes: 5
    env:
      CHANGES: ${{ needs.changes.result }}
      LINT: ${{ needs.lint.result }}
      TEST: ${{ needs.test.result }}
      RUN_TESTS: ${{ needs.changes.outputs.run-tests }}
    steps:
      - shell: bash
        run: |
          echo "changes=$CHANGES lint=$LINT test=$TEST run-tests=$RUN_TESTS"
          [[ "$CHANGES" == success && "$LINT" == success ]] || exit 1
          case "$RUN_TESTS" in
            true) [[ "$TEST" == success ]] ;;
            false) [[ "$TEST" == skipped ]] ;;
            *) exit 1 ;;
          esac
  ```

- To run a step after an earlier step failed, but not after cancellation, use `if: ${{ !cancelled() && (success() || steps.STEP_ID.outcome == 'failure') }}`. Without `!cancelled()`, a superseded run can keep its runner.
- Keep `if: always()`. A gate that its condition skips satisfies the required check, so do not use a condition that can skip it.
- Give the gate a name that no other workflow or status uses. Two checks with the same name can block merges.
- A gate result does not show which matrix legs ran. If some legs may fail or be skipped by design, check them explicitly.
- Keep unconditional checks that the organization or a ruleset requires. A gate replaces only the jobs it aggregates.

## Caching

- Prefer the built-in cache of `setup-*` actions. Defaults differ by action and major version. Read the README of the pinned version.
- For `actions/cache`, key by OS, architecture, toolchain version, and lockfile hash.
- Cache scope:
  - A `pull_request` run writes caches scoped to that pull request's merge ref. Base-branch runs do not restore them.
  - A pull request run can restore caches from its base branch, including for forks.
  - Cache poisoning becomes possible when untrusted code runs where it can write caches that trusted runs restore. Examples: a write-capable cache mode on `pull_request_target` or `workflow_run`, or untrusted code that runs on the default branch.
- Confirm that the steps read the cache that is restored. A Makefile or script can redirect the cache directory, for example with `GOCACHE` or `UV_CACHE_DIR`. Read the hit or miss from the log, not from the duration.
- Watch the repository cache quota and eviction. A cache that is evicted before reuse only costs time.

## Tools and Runners

- Confirm preinstalled tool versions from the job log. Runner images change.
- A queue on macOS jobs can come from the account's macOS concurrency limit. Move platform-independent checks off macOS first.
- A queue can also come from a shortage of one runner label. Compare the past queue times per label first. Before you redesign jobs, propose a probe for Phase 5: a temporary workflow that triggers only on a push to a probe branch, measures the queue of each candidate label, and runs the real job once, because it can be much slower there. Ask for approval of the push and of the later deletion of that branch. Check that the push starts no other workflow.
- When only one label is short, move the work that does not depend on the architecture to another label. If a required job still waits for the scarce label, its tier is an owner decision. State what is then found only after the merge, how to run the job on a branch, and when to move it back.
- Set `timeout-minutes` on every job that runs on a runner. A job that calls a reusable workflow cannot set `timeout-minutes`. Set it inside the called workflow.

## Security Baseline

Map each item to a risk for the project before you add it as a check.

- Pin each external action and reusable workflow to a full commit SHA with a version comment. Keep the pins updated with Dependabot or another update tool. If the repository uses a workflow dependency lockfile, follow its update process.
- Set top-level `permissions: {}` or `permissions: {contents: read}`. Grant more per job only where needed. Scopes that you do not list are set to none.
- Use `persist-credentials: false` on checkouts that do not push.
- Never check out, build, or run untrusted pull request code under `pull_request_target` or `workflow_run`, whatever the token permissions. Those triggers run in the base repository's context. Treat artifacts from untrusted runs as data. Check the reusable workflows that these triggers call, too.
- Do not run untrusted pull request code on persistent self-hosted runners.
- Do not interpolate untrusted context, such as titles, branch names, or commit messages, directly into `run:` scripts. Pass it through `env:` and quote the variable.
- Lint workflows with `actionlint`. Audit them with `zizmor`. Confirm that each tool fails the job when you intend it to block.
- Check that a scanner does not print the value that it matches. Logs of public repositories are public.
- Check whether secret scanning, push protection, and dependency review are already on at the repository or organization level before you add equivalent workflow steps.
- Add provenance attestations only when consumers verify them.

## Enterprise Organizations

This applies to EMU and other enterprise organizations.

- Read the enterprise and organization policies before you propose changes:
  - Allowed actions and reusable workflows. A marketplace action may be blocked.
  - Runner groups, larger runners, and self-hosted runners available to the repository.
  - Organization and enterprise rulesets, including rules that require workflows to pass.
- Do not apply the personal-account concurrency, cache, and billing figures. Ask the owner or read the organization settings.
- Do not add steps that send repository content to services outside the enterprise.
- If you cannot read a policy, record it as unverified and ask the owner.

## Volatile Facts

GitHub changes these values. Recheck each one in the linked source before you use it in a decision. The values were last checked on 2026-12-21.

| Fact | Value seen | Source |
|---|---|---|
| Standard hosted runner concurrency (total / macOS) | Free 20 / 5, Pro 40 / 5, Team 60 / 5, Enterprise 500 / 50 | https://docs.github.com/en/actions/reference/limits |
| Dependency cache | 10 GB per repository by default, adjustable with billing. Entries not accessed for 7 days become eligible for removal; actual removal can be later. Least recently accessed entries are evicted first. | https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching |
| Billing | Per-minute rates by runner SKU. Each job rounds up to whole minutes. Standard runners in public repositories are free. Larger runners are billed. | https://docs.github.com/en/billing/reference/actions-runner-pricing and https://docs.github.com/en/billing/concepts/product-billing/github-actions |
| Path filter evaluation | A match after the first 3,000 changed files can be missed. | https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax |
| `setup-node` cache (v6 and later) | Automatic npm caching when `package.json` declares npm in `packageManager` or `devEngines.packageManager`. Yarn and pnpm need opt-in. | https://github.com/actions/setup-node |
| `setup-go` cache | On by default. The key uses the root `go.mod` unless `cache-dependency-path` is set. | https://github.com/actions/setup-go |
