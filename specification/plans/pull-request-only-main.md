# Pull-request-only main for the lifecycle tooling

**Status:** ready-for-review | **Updated:** 2026-12-22T13:38:59Z
**Authors:** Claude Code (claude-opus-5-5) | **Created:** 2026-12-22T13:09:41Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/pull-request-only-main.md](history/pull-request-only-main.md)

## Goal

**Current behaviour:** In `samata-ml/workflow`, `main` changes only through GitHub pull requests merged as merge commits that carry PR-Evidence. The rulesets `pr-checks` and `code-owners` and the organisation ruleset `static-checks` enforce this (`specification/HUMAN.md` L34, Part C applied 2026-12-22). The lifecycle tooling and instructions still assume the private lane, where agents run `bun run git:land main` and the maintainer approves integration with `bun run git:land main --maintainer-approved`. `AGENTS.md` L34, L37 and L39, `global-skills/verify-implementation/SKILL.md` L31, `global-skills/implement/references/reporting.md` L84 and L103, `global-skills/create-plan/SKILL.md` L56, `global-skills/verify-plan/SKILL.md` L59, `docs/WORKFLOW.md` L57–L101 and the closing line printed by `close_plan.py` L971–L973 all send work to `main` that way. After PR #4's closure, the closing session offered exactly that land. A GitHub merge writes nothing to `agent-workflow-integrations.log`. `git:tidy` still deleted `plan/github-pull-requests-and-ci`, correctly, because `plan_integrated` accepts a plan tip that is an ancestor of `main`. Nothing documents that rule as the pull-request lane's proof of integration. The root scan's lifecycle-archive exemption (d7d706c) has one unit test, which covers only `specification/plans/archive/`. Docs do not record which Actions run a `Check:` row should cite now that the organisation's required copy of `static-checks` runs on pull requests.

**Target behaviour:** A repository whose `main` tip contains `.github/pr-evidence.json` is in the **pull-request lane**. There, no wrapper moves `main`. Specification-only work stays on its session branch. Plan work lands on `plan/<slug>` as before. Closure happens on `plan/<slug>` before the pull request. Agents hand the maintainer the branch, its head commit and the base commit, and the maintainer pushes the branch, opens the pull request and merges it with PR-Evidence. `git:tidy` proves integration by ancestry through the merge commit, with no log. A repository without that file keeps the private lane unchanged. Tests cover closure-shaped relinking through the root scan end to end. `docs/WORKFLOW.md` and `docs/repository-settings-baseline.md` say which run URL each `Check:` row cites.

**Why:** Agents in a public repository stop offering a land that the rulesets reject and that would leave local `main` diverged from GitHub. Consumers with no pull-request gate keep the private lane.

## Scope

**In scope**

- Lane detection and pull-request-lane refusals in `git_land.py`, plus a stale-`main` note in `git:sync`.
- Pull-request-lane behaviour in `close_plan.py`: `--integrated` refused, and a lane-specific closing line.
- Tests for both lanes, a merge-commit integration case for `git:tidy` with no log, and closure-shaped regression tests for the root scan's archive-link rule.
- Lane-aware instructions in `AGENTS.md` (`CLAUDE.md` is a symlink to it), the `verify-implementation`, `create-plan` and `verify-plan` skills, the reporting contract and `docs/WORKFLOW.md`.
- A record of which `static-checks` run GitHub reported on PR #4 and PR #5, and the `Check:` URL rule, in `docs/repository-settings-baseline.md` and `docs/WORKFLOW.md`.

**Out of scope**

- The backlog entry `codeowners-dir-star-nested-match`.
- Agents pushing branches, opening pull requests or merging. The never-push rule stays (maintainer decision of 2026-12-22).
- Consumer templates (`templates/samata-ml-AGENTS.md`, `templates/web-ml-AGENTS.md`, the onboarding files and settings templates) and the `templates/agent-permissions.md` runbook. Their repositories stay in the private lane until [v1-sibling-cuts.md](v1-sibling-cuts.md) adopts pull requests for them.
- Deriving `agent-workflow-integrations.log` records from GitHub merge commits, and post-merge closure.
- `templates/github/verify_merge.py` and the PR-Evidence grammar, which stay unchanged. Anything outside this repository's tooling and docs.

**Constraints and invariants**

- The private lane stays byte-for-byte compatible. Every existing test in `test_git_land.py` and `test_close_plan.py` passes unchanged, apart from new cases.
- Lane detection reads only local Git objects: `.github/pr-evidence.json` in the tree of the local `refs/heads/main`. It uses no network, no remote ref and no environment or `git config` override.
- `plan_integrated`, `read_integrations`, `record_integrations` and the log format do not change.
- Scripts stay standard-library Python, following SCRIPT-01–07 in `docs/script-standards.md`.
- `AGENTS.md` stays at most 13000 bytes. It is 12972 bytes now, so lane text replaces existing words or moves detail to `docs/WORKFLOW.md`. `global-skills/verify-implementation/SKILL.md` stays at most 8500 bytes (8157 now) and `reporting.md` at most 11000 bytes (8996 now). `global-skills/implement/scripts/test_workflow_pointers.py` L296–L307 enforces these limits.
- Agents never pass `--maintainer-approved`, never push and never open pull requests.

## Required reading

- `docs/WORKFLOW.md` L57–L101 (§ What agents do with Git, and what you do) and L287–L322 (§ Pull requests and merge evidence): the text T4 and T5 change.
- `global-skills/implement/scripts/git_land.py` L872–L910 (`publish_plan`), L1126 (`sync`), L1336–L1424 (`land`, the main refusal at L1370–L1383), L1743–L1769 (`plan_integrated`) and L2150–L2275 (argparse and dispatch).
- `global-skills/verify-implementation/scripts/close_plan.py` L107–L190 (`integrated_snapshot`, `closure_errors`), L683–L693 (`close`) and L956–L973 (the closing line).
- `templates/public-release/scan_root.py` L14–L18 and L81–L86, plus L170–L182, with its test `templates/public-release/test_scan_root.py` L130–L152.
- `global-skills/implement/scripts/test_workflow_pointers.py` L124–L145 and L290–L330: the byte budgets and pinned wording.
- `global-skills/implement/references/reporting.md` § Wrapper remedies: the `REMEDY:` actors.

## Codebase context

- **Relevant specifications:** `docs/WORKFLOW.md` L289 still says "The private `git:land` lane is unchanged". It has no lane rule and no `Check:` URL rule. `docs/repository-settings-baseline.md` L51 and L53 cover ruleset mode and required checks but say nothing about which run the PR page shows. `specification/HUMAN.md` L34 records Part C: organisation ruleset `static-checks` (id 30159671), retargeted to `samata-ml/workflow` only and pinned to `14e1195`. The archived plan [github-pull-requests-and-ci.md](archive/github-pull-requests-and-ci.md) required preserving `git:land` for private work, and this plan keeps that.
- **Relevant implementation:**
  - `git_land.py` L111 names `INTEGRATIONS` in the common Git directory. `record_integrations` (L1430–L1464) is called only from `land` (L1422–L1423) when `target == "main" and approved`. `read_integrations` (L1698–L1720) is read by `plan_integrated` (L1743–L1769) and by `close_plan.py` L24/L127. `plan_integrated` requires `plan_archived`, then returns true when the plan tip is missing or an ancestor of the revision, when a record matches, or when `git cherry` shows no `+` lines. `tidy` (L1951–L2145) deletes archived plan branches through it (L2100). `_assess` (L1881–L1948) uses it for the one-hour finished rule. `_cleanup` (L1482–L1596) runs only on an approved land.
  - `close_plan.py`: `integrated_snapshot` needs a log record (L124–L129, `ValueError("No matching recorded plan integration")`). Without `--integrated`, `closure_errors` uses `on_plan_branch` (L90–L104, ancestry only, no log). L972 prints "ask the maintainer to approve integration".
  - No script under `global-skills/` reads `.github/pr-evidence.json`. Only `templates/github/verify_merge.py` L204–L207 does, at the evidence base.
- **Tests and commands:** `bun run verify` runs `skills:test`, `release:test`, `github:test` and `plans:check`; `skills:test` discovers `global-skills/*/scripts/test_*.py`. Tests to reuse:
  - `global-skills/implement/scripts/test_git_land.py`: `Fixture` L27–L59, `PlanFixture` L881–L904, `PlanTidyTests` L1825 with `archived_plan` L1856 and `record()` L1930. Main refusal tests are at L455 and L3105.
  - `global-skills/verify-implementation/scripts/test_close_plan.py`: `integrated_fixture` L611–L625 and the tests at L627 and L642.
  - `templates/public-release/test_scan_root.py`: `test_links_into_lifecycle_archives_are_not_archive_links` L146 and `test_archive_and_broken_links_apply_to_markdown_only` L130.
  - `test_workflow_pointers.py::test_each_allowlist_entry_is_needed` L124–L145 scans the real repository root.
- **Web guidance:** None — repository tooling.
- **Visual reference:** None.
- **Domain skills:** None.
- **Evidence for T5:** These are the merge messages of `768d5b7` (PR #4) and `33417e7` (PR #5), with the run facts the maintainer supplied on 2026-12-22:
  - PR #4: GitHub ran the repository's own workflow `https://github.com/samata-ml/workflow/actions/workflows/462796957`. That was before the organisation ruleset was retargeted. The `static-checks-*` rows cite run `51013417572`.
  - PR #5: GitHub ran only the organisation's required copy, `https://github.com/samata-ml/workflow/actions/required_workflows/463715552`. The rows cite run `51029133750`.
  - Neither pull request had duplicate runs. `verify` rows cite runs `51013417534` and `51029133721`.
- **Assumptions requiring verification:** None.
- **Decision checklist:**
  - Specifications and documentation: `docs/WORKFLOW.md`, `docs/repository-settings-baseline.md`, `AGENTS.md`, the three skills and `reporting.md`.
  - Public contracts: the `git:land`, `git:sync` and `plans:close` CLI output in the pull-request lane only, with private-lane output unchanged.
  - Evidence: the tests listed per task.
  - Scope: each task's path fields, and commit IDs T1–T5.
  - Sources: the maintainer decisions of 2026-12-22 under Technical decisions.
  - Scripts: SCRIPT-01–07 apply to T1 and T2.
  - The repository has no `specification/decision-checklist.md`. `AGENTS.md` has no `## Repository boundary` section, and this hub repository plans no upstream work, so that rule is N/A.

## Technical decisions

| Decision                    | Chosen approach and rationale                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Rejected alternative / trade-off                                                                                                                |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| Lane declaration            | **Pull-request lane** if and only if `git cat-file -e refs/heads/main:.github/pr-evidence.json` succeeds in the repository. This is the file that `verify_merge.py` already needs from the activation commit onward, so it is versioned and identical in every clone. The private lane stays for every repository without it (maintainer decision of 2026-12-22).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | A `git config` key is per clone and can be forgotten. Reading the working tree or `HEAD` would let a session branch change the lane for itself. |
| Who pushes and opens the PR | The maintainer (maintainer decision of 2026-12-22). Agents commit, land plan work on `plan/<slug>` and hand off the branch name, head SHA, base SHA (local `main`) and, for a plan, the plan path and verified hash. The maintainer pushes, opens the PR, writes the PR-Evidence and merges. The never-push rule stays.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              | Agents pushing would need credentials and network in sandboxed sessions, and would relax a standing rule.                                       |
| `git:land main`             | In the pull-request lane, `land(root, "main", …)` raises `Blocked` before any write, with or without `approved` (maintainer decisions of 2026-12-22, revised the same day). The message is `main changes only through pull requests in this repository (.github/pr-evidence.json on main)`. The remedy is `("operator", "push <branch> at <head sha> and open a pull request against main; merge it with PR-Evidence (docs/WORKFLOW.md § Pull requests and merge evidence); after it merges, update local main with `git -C <qprimary> pull --ff-only origin main`, because git:sync main rebases onto local main")`. `<branch>` and `<head sha>` are filled in when the exception is raised. `<qprimary>` is a new placeholder that `_print_remedy` fills with `shlex.quote` of the primary checkout it already resolves for `<primary>`, or with the literal `<primary checkout>` when that lookup fails. The pinned publication (`--ff-only`/`--from-plan`, `publish_plan`) is refused the same way. `--final` with target `main` is refused too. | Allowing an approved local land would leave local `main` diverged from `origin/main`, since the rulesets reject a direct push.                  |
| Other wrapper commands      | In the pull-request lane, `git:sync <any>`, `git:land plan/<slug>`, `git:land <session branch>`, `git:status`, `git:release` and `git:tidy` behave as in the private lane. When `refs/remotes/origin/main` exists locally and is not an ancestor of `refs/heads/main`, `git:sync main` and `git:sync plan/<slug> --create` add the line `NOTE: local main is behind origin/main; the maintainer updates it with git -C <quoted primary> pull --ff-only origin main`. The path is the same primary checkout and quoting as `<qprimary>`. They still sync onto local `main`. The wrapper never fetches.                                                                                                                                                                                                                                                                                                                                                                                                                                                | Fetching inside the wrapper adds network access to every session.                                                                               |
| Closure timing              | Closure happens on `plan/<slug>` before the PR, as PR #4 did (closure commits 9789609 and d7d706c, then merge 768d5b7). The PR's `Plan:` row names the archived path and its verified hash (maintainer decision of 2026-12-22). One PR per plan.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Post-merge closure needs a second PR and a log record derived from GitHub merges.                                                               |
| Integration proof           | In the pull-request lane the log is never written or required. A GitHub merge commit makes the plan tip (its second parent) an ancestor of `main` once the maintainer fast-forwards local `main`. The existing ancestry rule in `plan_integrated` therefore proves integration for `tidy` and `_assess`. Deleting `plan/github-pull-requests-and-ci` was correct, and T1 pins it with a test. `close_plan.py --integrated` in the pull-request lane fails before any other check with `ValueError("--integrated is for the private lane; in a pull-request repository close on plan/<slug> before the pull request")`.                                                                                                                                                                                                                                                                                                                                                                                                                               | Writing log records from merge commits duplicates what ancestry already proves.                                                                 |
| Closing line                | `close_plan.py close` keeps `ARCHIVED: <path>`. The next line depends on the lane. Private lane: unchanged. Pull-request lane: `Commit {stem} closure: {summary}; land on plan/{stem}, then hand the maintainer plan/{stem} at its head to push and open a pull request.`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | A single neutral line would lose the explicit private-lane request for approval.                                                                |
| Lane helper location        | `git_land.py` gains `pr_lane(root: Path) -> bool`, the only implementation. `close_plan.py` imports it next to `read_integrations` (L24).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | A second copy in `close_plan.py` could drift.                                                                                                   |
| Instructions                | Every instruction that sends work to `main` gets a one-clause lane split. In the pull-request lane (`.github/pr-evidence.json` on `main`), hand off the branch and head for a pull request. Otherwise, use the existing private-lane text. `AGENTS.md` keeps one short sentence per bullet and points to `docs/WORKFLOW.md` § What agents do with Git for detail, so it stays within 13000 bytes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Separate per-lane instruction files would need a selection mechanism in every harness.                                                          |
| Check URL rule              | A `Check:` row cites the job URL `https://github.com/<owner>/<repo>/actions/runs/<run id>/job/<job id>` of the run on `Head` that GitHub reports for that check on the PR. In ruleset mode, the `static-checks-*` rows cite the run of the organisation's required workflow, which the Actions sidebar lists under `actions/required_workflows/<id>`. They never cite a workflow page or a run on another commit.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Citing the workflow page is not a reproducible record of one run.                                                                               |

### Interfaces and behaviour

- `pr_lane(root: Path) -> bool` runs `git cat-file -e refs/heads/main:.github/pr-evidence.json` and returns true on exit 0. A missing `main` branch or a missing file returns false. Any other Git failure raises `Blocked`, as other read helpers do. It checks only that the file exists. Malformed content is `verify_merge.py`'s concern.
- Pull-request-lane `land` refusal order: after `require_branch` and before `ensure_branch`, sync, formatting or any ref write. The first output line is `BLOCKED: …`, followed by `REMEDY: operator: …` with `<branch>` and `<head sha>` filled in from the session. The line ends with the post-merge update command `git -C <quoted primary checkout> pull --ff-only origin main`. Exit code 1.
- `_print_remedy` gains the `<qprimary>` placeholder alongside the existing ones. It is listed in the `Blocked` docstring and in `_print_remedy`'s docstring. Existing placeholders and their output are unchanged.
- `close_plan.py check|close --integrated …` in the pull-request lane: exit 1 with the `ValueError` text above on stderr, and no files changed. Without `--integrated`, closure behaves exactly as today (`on_plan_branch`).
- Handoff contents (reporting contract, under Needs your action):
  - Specification-only work: branch `<session branch>` at `<head sha>`, based on `main` at `<base sha>`, and `Plan: none` or the plan path.
  - Plan work after closure: `plan/<slug>` at `<head sha>`, with `Plan: <archived path> <verified hash>`.
  - Either way, the maintainer pushes, opens the PR and merges per `docs/WORKFLOW.md` § Pull requests and merge evidence, then runs `git -C <primary checkout> pull --ff-only origin main` with the absolute path filled in.

## Specification changes

- [ ] `docs/WORKFLOW.md` § What agents do with Git, and what you do states both lanes, how a repository declares the pull-request lane, the maintainer's push/PR/merge jobs and the post-merge `git -C <primary checkout> pull --ff-only origin main` (needed because `git:sync main` rebases onto local `main`), and that ancestry through the merge commit proves integration with no log.
- [ ] `docs/WORKFLOW.md` § Pull requests and merge evidence replaces "The private `git:land` lane is unchanged" with the lane rule. It states the `Check:` URL rule and that closure happens on `plan/<slug>` before the PR.
- [ ] `docs/repository-settings-baseline.md` Part C records the run that GitHub reported for `static-checks` before and after retargeting (PR #4 and PR #5), with no duplicate runs, and points to the `Check:` URL rule.
- [ ] `AGENTS.md` § Git workflow (Target branch, Land, Integration, Clean-up) is lane-aware.

## Implementation tasks

### T1 — Lane detection and pull-request-lane refusals in git_land

- **Depends on:** None
- **Risk:** needs care — the shared Git wrapper, which every session uses. The private lane must not change.
- **Likely files:** `global-skills/implement/scripts/git_land.py`, `global-skills/implement/scripts/test_git_land.py`
- **Must not touch:** `templates/github/` — the verifier and grammar stay unchanged; `global-skills/verify-implementation/` — T2
- **Implementation:**
  - Add `pr_lane` as specified.
  - In `land`, refuse target `main` in the pull-request lane as decided, before any write, whatever the values of `approved`, `final` and `cleanup`.
  - Add the `<qprimary>` remedy placeholder as specified.
  - Refuse the pinned publication path (`publish_plan` and its `--ff-only`/`--from-plan` dispatch) the same way.
  - Add the stale-`main` `NOTE:` to `sync` for target `main` and for `--create` of a plan branch.
  - Change nothing else: `record_integrations`, `read_integrations`, `plan_integrated`, `tidy`, `_assess` and `_cleanup` keep their code.
  - Add fixtures that commit `.github/pr-evidence.json` (content `{"version": 1, "required_checks": [], "optional_checks": []}`) on `main`. Reuse `Fixture` and `PlanFixture`.
- **Acceptance criteria:**
  - [ ] Pull-request lane: a session with a specification-only commit and one with a non-specification commit both get `BLOCKED:` and a `REMEDY: operator:` line, with and without `--maintainer-approved`. The line names the branch and head SHA and ends with `git -C <the fixture's primary checkout, shell-quoted> pull --ff-only origin main`. The `main` ref, the target worktree and the integration log are unchanged.
  - [ ] Pull-request lane: `--ff-only --from-plan` publication is refused the same way, and no ref moves.
  - [ ] `<qprimary>` expands to the shell-quoted primary checkout. A primary path containing a space round-trips through `shlex.split`. When the lookup fails, it expands to `<primary checkout>`. Remedies that use the existing placeholders print exactly as before.
  - [ ] Pull-request lane: `git:land plan/<slug>` and `git:sync main` still succeed exactly as in the private lane.
  - [ ] `git:sync main` prints the stale-`main` `NOTE:` only when `refs/remotes/origin/main` exists and is not an ancestor of local `main`. It prints nothing extra when the ref is absent or equal.
  - [ ] Tidy test: an archived plan branch whose tip is the second parent of a two-parent merge commit on `main`, with no integration log, is listed for deletion and deleted by `--apply`. A plan branch with one extra commit after that merge is kept. Reuse an existing test if one already asserts this ancestor case for a merge commit; otherwise add one.
  - [ ] `pr_lane` returns false with no `main` branch, and false when the file is only on a session branch or only in the working tree.
  - [ ] Every existing `test_git_land.py` test passes unchanged.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

### T2 — Pull-request lane in close_plan

- **Depends on:** T1
- **Risk:** routine
- **Likely files:** `global-skills/verify-implementation/scripts/close_plan.py`, `global-skills/verify-implementation/scripts/test_close_plan.py`
- **Must not touch:** `global-skills/implement/scripts/git_land.py` — import `pr_lane` only
- **Implementation:**
  - Import `pr_lane` with `read_integrations`.
  - In `closure_errors` (or before `integrated_snapshot`), refuse `integrated` in the pull-request lane with the decided `ValueError`.
  - Choose the closing line printed after `close` by lane.
- **Acceptance criteria:**
  - [ ] Pull-request lane: `check` and `close` with `--integrated` exit 1 with the decided message, and nothing changes on disk.
  - [ ] Pull-request lane: closure on a session branch synced to `plan/<slug>` succeeds without `--integrated` and prints the pull-request closing line.
  - [ ] Private lane: `test_close_verified_post_integration_plan` and `test_integrated_close_refuses_missing_record_or_new_unlanded_work` pass unchanged, and the closing line is unchanged.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

### T3 — Closure-shaped archive-link regression tests

- **Depends on:** None
- **Risk:** routine
- **Likely files:** `templates/public-release/test_scan_root.py`, `global-skills/verify-implementation/scripts/test_close_plan.py`
- **Must not touch:** `templates/public-release/scan_root.py`, `templates/public-release/scan-allowlist.json` — the d7d706c behaviour is the contract under test
- **Implementation:** The existing unit test (L146) covers one `specification/plans/archive/` link. It does not cover `specification/requests/archive/`, a root-absolute link, a link that leaves the root, or a real closure. Add the following.
  - **Unit cases in `test_scan_root.py`:**
    - A link into `specification/requests/archive/` passes.
    - A root-absolute `/specification/plans/archive/x.md` passes.
    - A link into another `archive/` folder, such as `docs/archive/old.md`, is still an `archive-link`.
    - A `../`-heavy link that resolves outside the scanned root but ends in `specification/plans/archive/x.md` is still an `archive-link`.
  - **End-to-end case in `test_close_plan.py`:**
    - Use the existing closure fixture.
    - Cite the plan from `docs/a.md` and `specification/README.md` before closure.
    - Run `close` and load `templates/public-release/scan_root.py` by path with `importlib`, as `test_close_plan.py` loads its siblings.
    - Assert that `scan_root(<fixture root>)` returns no `archive-link` or `broken-link` finding.
    - Assert that the relinked lines point under `specification/plans/archive/`.
- **Acceptance criteria:**
  - [ ] The four unit cases pass against the current `scan_root.py`.
  - [ ] The end-to-end case passes against the current code, and fails if `in_lifecycle_archive` is made to return false. Check this locally and record it in the completion evidence; do not commit the mutation.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

### T4 — Lane-aware instructions

- **Depends on:** T1, T2
- **Risk:** needs care — byte budgets and pinned wording in `test_workflow_pointers.py`, and every agent session reads these files
- **Likely files:** `AGENTS.md`, `global-skills/verify-implementation/SKILL.md`, `global-skills/implement/references/reporting.md`, `global-skills/create-plan/SKILL.md`, `global-skills/verify-plan/SKILL.md`, `docs/WORKFLOW.md`, `global-skills/implement/scripts/test_workflow_pointers.py` — only if a pinned phrase must change, never a budget
- **Must not touch:** `CLAUDE.md` — a symlink to `AGENTS.md`; `templates/` — consumer templates are out of scope
- **Implementation:**
  - **`AGENTS.md` § Git workflow:**
    - **Target branch:** in the pull-request lane, specification-only work and other work stay on the session branch for a pull request.
    - **Land:** in the pull-request lane, `git:land main` is refused. Hand off the branch and head instead.
    - **Integration:** in the pull-request lane, plans reach `main` by the maintainer's merge of `plan/<slug>` after closure.
    - **Clean-up:** `git:tidy` proves integration by ancestry.
    - Each change is one clause, with detail in `docs/WORKFLOW.md`.
  - **`verify-implementation/SKILL.md` L31:** in the pull-request lane, after closure lands on `plan/<slug>`, hand off `plan/<slug>` at its head for a pull request in place of the integration request.
  - **`reporting.md`:**
    - L84: give both lanes' handoffs.
    - G2 (L103): add a pull-request-lane line. `git:land main` is refused, so hand off the branch.
    - L48 example: unchanged.
  - **`create-plan/SKILL.md` step 10 and `verify-plan/SKILL.md` step 9:** in the pull-request lane, specification-only work is committed on the session branch and handed off for a pull request, with no land on `main`.
  - **`docs/WORKFLOW.md`:** apply the two Specification changes items for the lane rule and closure timing. Add the maintainer jobs: push, open the PR, merge with evidence, then `git -C <primary checkout> pull --ff-only origin main`, with the reason that `git:sync main` rebases onto local `main`.
- **Acceptance criteria:**
  - [ ] Every file above names the lane test (`.github/pr-evidence.json` on `main`) or links to the WORKFLOW section that does. None of them tells an agent in the pull-request lane to run `git:land main` or to ask for `--maintainer-approved`.
  - [ ] Private-lane instructions keep their meaning.
  - [ ] `test_workflow_pointers.py` passes with the budgets unchanged, and `AGENTS.md` is at most 13000 bytes.
  - [ ] `bun run verify` passes, including `test_each_allowlist_entry_is_needed` on the real root.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

### T5 — Part C run record and Check URL rule

- **Depends on:** None
- **Risk:** routine
- **Likely files:** `docs/repository-settings-baseline.md`, `docs/WORKFLOW.md`
- **Must not touch:** `.github/` — no workflow or evidence-config change; `specification/HUMAN.md` — Part C is already recorded
- **Implementation:**
  - **Part C bullets in `docs/repository-settings-baseline.md`:** add a dated bullet, "Required-workflow runs (observed 2026-12-22)". It says:
    - On PR #4, before the organisation ruleset was retargeted, GitHub ran the repository's own `static-checks.yml` (workflow 462796957, run 51013417572).
    - On PR #5, after retargeting, GitHub ran only the organisation's required copy (required workflow 463715552, run 51029133750).
    - Neither pull request had duplicate runs.
    - `static-checks-*` `Check:` rows cite the job URL of the run GitHub reports on the PR head, which in ruleset mode is the required copy.
  - **`docs/WORKFLOW.md` § Pull requests and merge evidence:** add the `Check:` URL rule under "Author the evidence", linking to that bullet.
- **Acceptance criteria:**
  - [ ] Both documents state the URL form `https://github.com/<owner>/<repo>/actions/runs/<run id>/job/<job id>`, the run-on-`Head` requirement and the ruleset-mode source of `static-checks-*` rows.
  - [ ] The PR #4 and PR #5 facts match the merge messages of `768d5b7` and `33417e7`.
  - [ ] `bun run verify` passes, so the root scan accepts the new links and run IDs.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria met.
- [ ] Relevant verification commands from `AGENTS.md` pass with no new failures.
- [ ] Type-check, lint, and build checks pass; the staged-file hook and landing gate enforce formatting.
- [ ] Accessibility (WCAG 2.2 AA), privacy/security, and contract-compatibility checks completed where applicable.
- [ ] Every item under _Specification changes_ is ticked, and specifications match the implemented code.
- [ ] No unintended changes outside the tasks' likely files.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:**
  - Local `main` goes stale after GitHub merges until the maintainer runs `git -C <primary checkout> pull --ff-only origin main`. Until then, `git:sync` bases sessions on old `main`, and `git:tidy` cannot prove integration. The `git:land main` remedy line, the T1 `NOTE:` and the WORKFLOW maintainer job all give that command. Owner: maintainer.
  - This plan's own implementation runs in the pull-request lane. Its implementer lands tasks on `plan/pull-request-only-main` as usual. The plan reaches `main` through a PR that the maintainer merges, after closure on the plan branch.
  - In the pull-request lane, specification-only sessions never land, so `--final` is not set. `git:tidy` falls back to the merged-and-idle rules. Owner: maintainer, by archiving app sessions.

## Escalations

None.

## Review fixes

None.
