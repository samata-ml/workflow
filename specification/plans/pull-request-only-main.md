# Pull-request-only main for the lifecycle tooling

**Status:** ready-for-review | **Updated:** 2026-12-22T15:59:36Z
**Authors:** Claude Code (claude-opus-5-5) | **Created:** 2026-12-22T13:09:41Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/pull-request-only-main.md](history/pull-request-only-main.md)

## Goal

**Current behaviour:** In `samata-ml/workflow`, `main` changes only through GitHub pull requests merged as merge commits that carry PR-Evidence. The rulesets `pr-checks` and `code-owners` and the organisation ruleset `static-checks` enforce this (`specification/HUMAN.md` L34, Part C applied 2026-12-22). The lifecycle tooling and instructions still assume the private lane, where agents run `bun run git:land main` and the maintainer approves integration with `bun run git:land main --maintainer-approved`. `AGENTS.md` L34, L37 and L39, `global-skills/verify-implementation/SKILL.md` L31, `global-skills/implement/references/reporting.md` L84 and L103, `global-skills/create-plan/SKILL.md` L56, `global-skills/verify-plan/SKILL.md` L59, `docs/WORKFLOW.md` L57–L101 and the closing line printed by `close_plan.py` L971–L973 all send work to `main` that way. After PR #4's closure, the closing session offered exactly that land. A GitHub merge writes nothing to `agent-workflow-integrations.log`. `git:tidy` still deleted `plan/github-pull-requests-and-ci`, correctly, because `plan_integrated` accepts a plan tip that is an ancestor of `main`. Nothing documents that rule as the pull-request lane's proof of integration. The root scan's lifecycle-archive exemption (d7d706c) has one unit test, which covers only `specification/plans/archive/`. Docs do not record which Actions run a `Check:` row should cite now that the organisation's required copy of `static-checks` runs on pull requests.

**Target behaviour:** A repository whose `main` tip contains `.github/pr-evidence.json` is in the **pull-request lane**. There, no wrapper moves `main`. `create-plan` creates `plan/<slug>` when it first writes a plan. Every later phase lands on that branch: authoring, plan review, the `finalise-plan` loop, implementation, review fixes and closure. Closure happens on `plan/<slug>` before its one pull request. If `main` moves first, the maintainer brings the branch up to date with the existing `git:sync plan/<slug> --refresh-from-main`, which adds a clean merge commit and rewrites nothing, and `github:verify candidate` accepts the result. Work with no plan, such as docs or request decisions, stays on its session branch and gets its own pull request. Agents hand the maintainer the branch, its head commit and the base commit, and the maintainer pushes the branch, opens the pull request and merges it with PR-Evidence. `git:tidy` proves integration by ancestry through the merge commit, with no log. A repository without that file keeps the private lane unchanged. Tests cover closure-shaped relinking through the root scan end to end. `docs/WORKFLOW.md` and `docs/repository-settings-baseline.md` say which run URL each `Check:` row cites.

**Why:** Agents in a public repository stop offering a land that the rulesets reject and that would leave local `main` diverged from GitHub. Consumers with no pull-request gate keep the private lane.

## Scope

**In scope**

- Lane detection and pull-request-lane refusals in `git_land.py`, plus a stale-`main` note in `git:sync`.
- In the pull-request lane, `git:sync plan/<slug> --create` can create the branch before the plan exists on `main`.
- `--refresh-from-main` as the pull-request lane's way to bring `plan/<slug>` up to date. It gains automatic reconciliation of the plan index. Code conflicts go through a reviewed `{slug} R{n}:` merge that `implement` makes, with `task_gate` merge-mode scope checks. `verify_merge.py` accepts both results and nothing else. Tests cover each path end to end through `github:verify candidate`.
- Pull-request-lane behaviour in `close_plan.py`: `--integrated` refused, and a lane-specific closing line.
- Tests for both lanes, a merge-commit integration case for `git:tidy` with no log, and closure-shaped regression tests for the root scan's archive-link rule.
- Lane-aware instructions in `AGENTS.md` (`CLAUDE.md` is a symlink to it), the `verify-implementation`, `create-plan`, `verify-plan` and `finalise-plan` skills and their `references/` files (`pending-intake.md`, both `delegated-phase.md`), the reporting contract and `docs/WORKFLOW.md`.
- A record of which `static-checks` run GitHub reported on PR #4 and PR #5, and the `Check:` URL rule, in `docs/repository-settings-baseline.md` and `docs/WORKFLOW.md`.

**Out of scope**

- The backlog entry `codeowners-dir-star-nested-match`.
- Agents pushing branches, opening pull requests or merging. The never-push rule stays (maintainer decision of 2026-12-22).
- Consumer templates (`templates/samata-ml-AGENTS.md`, `templates/web-ml-AGENTS.md`, the onboarding files and settings templates) and the `templates/agent-permissions.md` runbook. Their repositories stay in the private lane until [v1-sibling-cuts.md](v1-sibling-cuts.md) adopts pull requests for them.
- Deriving `agent-workflow-integrations.log` records from GitHub merge commits, and post-merge closure.
- The PR-Evidence grammar and every `verify_merge.py` rule other than the two update-merge extensions. Anything outside this repository's tooling and docs.

**Constraints and invariants**

- The private lane stays byte-for-byte compatible. Every existing test in `test_git_land.py` and `test_close_plan.py` passes unchanged, apart from new cases.
- Lane detection reads only local Git objects: `.github/pr-evidence.json` in the tree of the local `refs/heads/main`. It uses no network, no remote ref and no environment or `git config` override.
- `plan_integrated`, `read_integrations`, `record_integrations` and the log format do not change.
- Scripts stay standard-library Python, following SCRIPT-01–07 in `docs/script-standards.md`.
- `AGENTS.md` stays at most 13000 bytes. It is 12972 bytes now, so lane text replaces existing words or moves detail to `docs/WORKFLOW.md`. `global-skills/verify-implementation/SKILL.md` stays at most 8500 bytes (8157 now) and `reporting.md` at most 11000 bytes (8996 now). `global-skills/implement/scripts/test_workflow_pointers.py` L296–L307 enforces these limits.
- Agents never pass `--maintainer-approved`, never push and never open pull requests.

## Required reading

- `docs/WORKFLOW.md` L57–L101 (§ What agents do with Git, and what you do) and L287–L322 (§ Pull requests and merge evidence): the text T4 and T5 change.
- `global-skills/implement/scripts/git_land.py` L553–L587 (`create_plan_branch`), L621–L631 (`pinned_session`), L757–L842 (`refresh_from_main`), L872–L927 (`publish_plan`), L948–L956 (`ensure_branch`), L1126–L1182 (`sync`), L1336–L1424 (`land`, the main refusal at L1370–L1383), L1743–L1769 (`plan_integrated`) and L2150–L2275 (argparse and dispatch).
- `global-skills/verify-implementation/scripts/close_plan.py` L107–L190 (`integrated_snapshot`, `closure_errors`), L683–L693 (`close`) and L956–L973 (the closing line).
- `templates/public-release/scan_root.py` L14–L18 and L81–L86, plus L170–L182, with its test `templates/public-release/test_scan_root.py` L130–L152.
- `global-skills/implement/scripts/test_workflow_pointers.py` L124–L145 and L290–L330: the byte budgets and pinned wording.
- `global-skills/implement/references/reporting.md` § Wrapper remedies: the `REMEDY:` actors.
- `templates/github/verify_merge.py` L316–L408 (`check_plan`, the update-merge rule at L348–L365), with `templates/github/test_verify_merge.py` L93–L125 (`Scenario`), L248–L257 (candidate evidence file) and L521–L572 (update-merge tests). `templates/github/fixture_repo.py` (`Repo`).
- `docs/WORKFLOW.md` L166–L180: the existing refresh and pinned-publication procedure.
- `global-skills/finalise-plan/SKILL.md` L45–L60: target resolution and `check-handoff`.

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
  - Scope: each task's path fields, and commit IDs T1–T7.
  - Sources: the maintainer decisions of 2026-12-22 under Technical decisions.
  - Scripts: SCRIPT-01–07 apply to T1 and T2.
  - The repository has no `specification/decision-checklist.md`. `AGENTS.md` has no `## Repository boundary` section, and this hub repository plans no upstream work, so that rule is N/A.

## Technical decisions

| Decision                    | Chosen approach and rationale                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Rejected alternative / trade-off                                                                                                                                                                                                                                                                                  |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Lane declaration            | **Pull-request lane** if and only if `git cat-file -e refs/heads/main:.github/pr-evidence.json` succeeds in the repository. This is the file that `verify_merge.py` already needs from the activation commit onward, so it is versioned and identical in every clone. The private lane stays for every repository without it (maintainer decision of 2026-12-22).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | A `git config` key is per clone and can be forgotten. Reading the working tree or `HEAD` would let a session branch change the lane for itself.                                                                                                                                                                   |
| Who pushes and opens the PR | The maintainer (maintainer decision of 2026-12-22). Agents commit, land plan work on `plan/<slug>` and hand off the branch name, head SHA, base SHA (local `main`) and, for a plan, the plan path and verified hash. The maintainer pushes, opens the PR, writes the PR-Evidence and merges. The never-push rule stays.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | Agents pushing would need credentials and network in sandboxed sessions, and would relax a standing rule.                                                                                                                                                                                                         |
| `git:land main`             | In the pull-request lane, `land(root, "main", …)` raises `Blocked` with or without `approved`. It does so after `ensure_branch`, so a detached worktree first gets its `session/<name>` branch and the remedy can name it, and before any sync, formatting or ref write to `main` (maintainer decisions of 2026-12-22, revised the same day). The message is `main changes only through pull requests in this repository (.github/pr-evidence.json on main)`. The remedy is `("operator", "push <branch> at <head sha> and open a pull request against main; merge it with PR-Evidence (docs/WORKFLOW.md § Pull requests and merge evidence); after it merges, update local main with `git -C <qprimary> pull --ff-only origin main`, because git:sync main rebases onto local main")`. `<branch>` and `<head sha>` are filled in when the exception is raised. `<qprimary>` is a new placeholder that `_print_remedy` fills with `shlex.quote` of the primary checkout it already resolves for `<primary>`, or with the literal `<primary checkout>` when that lookup fails. The pinned publication (`land main --ff-only --from-plan …`, `publish_plan`) is refused at the start of `publish_plan`, before `pinned_session`. It uses the same message and remedy, with `<branch>` set to the `--from-plan` branch and `<head sha>` to `--expect-plan`. `--final` with target `main` is refused too.                                                                                                                                                                                                                                                                                                                                                                                                    | Allowing an approved local land would leave local `main` diverged from `origin/main`, since the rulesets reject a direct push.                                                                                                                                                                                    |
| Other wrapper commands      | In the pull-request lane, `git:sync <any>`, `git:land plan/<slug>`, `git:land <session branch>`, `git:status`, `git:release` and `git:tidy` behave as in the private lane. When `refs/remotes/origin/main` exists locally and is not an ancestor of `refs/heads/main`, `git:sync main` and `git:sync plan/<slug> --create` add the line `NOTE: local main is behind origin/main; the maintainer updates it with git -C <quoted primary> pull --ff-only origin main`. The path is the same primary checkout and quoting as `<qprimary>`. They still sync onto local `main`. The wrapper never fetches.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Fetching inside the wrapper adds network access to every session.                                                                                                                                                                                                                                                 |
| Closure timing              | Closure happens on `plan/<slug>` before the PR, as PR #4 did (closure commits 9789609 and d7d706c, then merge 768d5b7). The PR's `Plan:` row names the archived path and its verified hash (maintainer decision of 2026-12-22). One PR per plan.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | Post-merge closure needs a second PR and a log record derived from GitHub merges.                                                                                                                                                                                                                                 |
| Plan branch from authoring  | In the pull-request lane, `plan/<slug>` exists from the first authoring session (maintainer decision of 2026-12-22). `create-plan` runs `bun run git:sync plan/<slug> --create` before editing and lands with `bun run git:land plan/<slug>`. `verify-plan`, both delegated phases, `finalise-plan`, `implement` and `verify-implementation` all target `plan/<slug>`. `finalise-plan`'s snapshot creates the branch with `--create` when it is missing, so target resolution never changes during the loop. In the pull-request lane only, `create_plan_branch` drops its requirement that `specification/plans/<slug>.md` exist on `main`, and still refuses when `main` holds that path as an archive receipt or holds `specification/plans/archive/<slug>.md`. The private lane keeps the current rule. Every plan commit's subject starts with `{slug} plan:`, `{slug} review:`, `{slug} T{n}:`, `{slug} R{n}:` or `{slug} closure:`, so `verify_merge.py` rule 7 accepts the plan's pull request with `Plan:` set. Request-intake decisions are not plan commits. They stay on the session branch and get their own pull request, and the strict up-to-date rule in `pr-checks` serialises competing decisions in place of the primary's fast-forward check.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | One merged pull request per specification step needs several PRs per plan and a pull of local `main` before each phase. Syncing onto another session's branch needs a new, fragile target kind.                                                                                                                   |
| Updating `plan/<slug>`      | `pr-checks` is strict, so the PR branch must contain `main`'s tip. The command is the existing `bun run git:sync plan/<slug> --refresh-from-main --maintainer-approved --expect-plan <full plan oid> --expect-main <full main oid>`. `refresh_from_main` (L757–L842) builds a `merge-tree` merge with `commit-tree -p <plan> -p <main>`. A clean merge is used as is. The only conflict it resolves is the index one described under Conflicts, and it refuses every other conflict and any change to the plan, its receipt or its index row. It moves `plan/<slug>` forward by a verified ref transaction and never rewrites history. That two-parent commit is what `verify_merge.py` L348–L365 accepts as an update merge: its second parent is `main`, which is reachable from `Base`, and its tree equals the clean merge or the recomputed index reconciliation. **Actor:** the maintainer, because the command needs `--maintainer-approved`. They run it in a clean session worktree whose `HEAD` is local `main`, or from the primary checkout with `--worktree <that session>`. They first run `git -C <primary> pull --ff-only origin main` and leave no other session writing either ref. **When:** before the plan's final review if local `main` is not an ancestor of `plan/<slug>`. `verify-implementation` checks this in the pull-request lane before its audit and, if needed, hands off the command with both object IDs filled in. After a refresh, the maintainer pushes `plan/<slug>`, and because the head changed, re-review follows `docs/WORKFLOW.md` § Re-review. The merge commit's author is the clone's identity, so `static-checks-dco` exempts it only when that email is listed in `.github/MAINTAINERS` and the maintainer opened the PR. The DCO check is unchanged. | GitHub's "Update branch" button creates the merge on `origin`, so local `plan/<slug>` falls behind and needs a fetch. Rebasing `plan/<slug>` onto `main` rewrites a shared branch and changes reviewed task commits.                                                                                              |
| Conflicts                   | Maintainer decision of 2026-12-22: the plan index is reconciled automatically by refresh, and code conflicts go through reviewed `main-conflict` R merges. The full rule is in § Conflict handling below, outside this table so that inline code stays intact.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | `merge=union` in `.gitattributes` duplicated a neighbouring row in the author's test, and `merge-tree` ignores it in a bare clone, so verification would depend on the clone. Rebasing the plan branch rewrites shared history. An index-only auto-resolution would leave code conflicts with no route to `main`. |
| Integration proof           | In the pull-request lane the log is never written or required. A GitHub merge commit makes the plan tip (its second parent) an ancestor of `main` once the maintainer fast-forwards local `main`. The existing ancestry rule in `plan_integrated` therefore proves integration for `tidy` and `_assess`. Deleting `plan/github-pull-requests-and-ci` was correct, and T1 pins it with a test. `close_plan.py --integrated` in the pull-request lane fails before any other check with `ValueError("--integrated is for the private lane; in a pull-request repository close on plan/<slug> before the pull request")`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Writing log records from merge commits duplicates what ancestry already proves.                                                                                                                                                                                                                                   |
| Closing line                | `close_plan.py close` keeps `ARCHIVED: <path>`. The next line depends on the lane. Private lane: unchanged. Pull-request lane: `Commit {stem} closure: {summary}; land on plan/{stem}, then hand the maintainer plan/{stem} at its head to push and open a pull request.`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | A single neutral line would lose the explicit private-lane request for approval.                                                                                                                                                                                                                                  |
| Lane helper location        | `git_land.py` gains `pr_lane(root: Path) -> bool`, the only implementation. `close_plan.py` imports it next to `read_integrations` (L24).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | A second copy in `close_plan.py` could drift.                                                                                                                                                                                                                                                                     |
| Instructions                | Every instruction that sends work to `main` gets a one-clause lane split. In the pull-request lane (`.github/pr-evidence.json` on `main`), hand off the branch and head for a pull request. Otherwise, use the existing private-lane text. `AGENTS.md` keeps one short sentence per bullet and points to `docs/WORKFLOW.md` § What agents do with Git for detail, so it stays within 13000 bytes.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Separate per-lane instruction files would need a selection mechanism in every harness.                                                                                                                                                                                                                            |
| Check URL rule              | A `Check:` row cites the job URL `https://github.com/<owner>/<repo>/actions/runs/<run id>/job/<job id>` of the run on `Head` that GitHub reports for that check on the PR. In ruleset mode, the `static-checks-*` rows cite the run of the organisation's required workflow, which the Actions sidebar lists under `actions/required_workflows/<id>`. They never cite a workflow page or a run on another commit.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Citing the workflow page is not a reproducible record of one run.                                                                                                                                                                                                                                                 |

### Conflict handling

**Index conflicts.** Every plan branch edits `specification/plans/README.md`, and adjacent row edits conflict. A plan branch that already contains main's row plus its own still conflicts; the author confirmed this with `git merge-tree` on Git 2.56.1.

- New `plan_index.reconcile(main_index: str, plan_index: str, base_index: str, source: str) -> str` returns `main_index` with the row for `source` taken from `plan_index`. It replaces main's row for that key in place, or appends the row at the end of the table when main has none. It raises `ValueError` when `plan_index` differs from `base_index` in any row other than the row for `source`, or when either table does not parse.
- When `merge-tree --write-tree --name-only` reports `specification/plans/README.md` as the **only** conflicted path, `refresh_from_main` writes the merge tree with that file replaced by `reconcile(main, plan, merge base, plan path)`. It uses a temporary index (`GIT_INDEX_FILE`, `read-tree`, `update-index --cacheinfo`, `write-tree`) and then commits as for a clean merge.
- `verify_merge.py` accepts a two-parent update merge whose `merge-tree` conflicts only on that path when its tree equals the same recomputation. The source is the `Plan:` path, or else the plan path at `Head` whose index row changed since `Base`. Every other tree difference fails `update-merge`.

**Code conflicts.** When any other path conflicts, refresh prints `BLOCKED: Refresh merge conflicts in <paths>` with `REMEDY: decision: record one main-conflict review fix per path in verify-implementation`. The ref and the session do not change.

- **Mixed conflicts.** When code paths and `specification/plans/README.md` both conflict, `<paths>` lists every conflicted path, the index included, in `git merge-tree` order. The index therefore gets its own `main-conflict` entry like any other path. Its resolution rule is fixed: take main's file and keep this plan's row from the plan side, which is the result `reconcile` would give. `verify-implementation` checks the resolved index against that rule in its audit of the R merge.
- **Entry shape.** The entries use the existing remediation format (`global-skills/verify-implementation/references/remediation-format.md`, parsed by `plan_structure.scope_rules` L155–L170). There is one entry per conflicted path:

  ```markdown
  - [ ] **R{n}** `<path>` `main-conflict` — Resolve the conflict with main in <path>. Test: the merge with main resolves <path> and `bun run verify` passes.
  ```

  The fixed symbol `main-conflict` (no slash) marks these entries. As for every R entry, the only Likely file is the path, and the deny rules come from the plan-wide **Must not touch:** under Scope. No format change is needed.
- **Main-conflict group.** The group is every unchecked R entry with the symbol `main-conflict`. `verify-implementation` records those entries as a changes-requested finding.
- **Resolution by implement.** `implement` performs the whole group in one merge:
  1. In its session synced to `plan/<slug>`, it runs `git merge --no-ff --no-commit main` and resolves every conflict.
  2. It runs `plans:task --check-scope --task R<m>`, where R<m> is the group's lowest ID.
  3. It runs `--complete` for every entry in the group, while `MERGE_HEAD` still exists.
  4. It commits with subject `{slug} R<m>: resolve conflicts with main` and lands with `git:land plan/<slug>`.

  The pre-commit hook may reformat staged files that came from `main`. Those edits are resolution paths: they warn, and fail only when they match the plan-wide Must not touch. If `plan/<slug>` moves between steps 1 and 4, the fast path below does not apply and `git:land` blocks through the existing `own_upstream` refusal. `implement` then stops and reports, and the merge is redone in a fresh session.

**R-merge fast path in `sync`.** Without it, `land` would refuse the merge: `sync` sees main's commits in the session and takes the `rebase --onto` path (`main_only_commits`, `git_land.py` L1046–L1062), where `own_upstream` (L1073–L1089) blocks. The fast path is checked first, and it applies only when **all** of these hold:

1. the repository is in the pull-request lane (`pr_lane(root)`); in the private lane the existing path always runs, byte for byte;
2. the target is `plan/<slug>`, and its tip is an ancestor of `HEAD`;
3. on the first-parent chain `git rev-list --first-parent --parents <plan tip>..HEAD`, every two-parent commit **qualifies**: its second parent is an ancestor of local `main`, and its subject matches `{slug} R{n}:`, where R{n} is a `main-conflict` entry under `## Review fixes` in the plan at `HEAD`;
4. the chain contains **at least one** qualifying two-parent commit;
5. no single-parent commit on the chain is an ancestor of local `main` (`git merge-base --is-ancestor <commit> main` fails for each), so none of main's own commits can be carried onto the plan branch on the first-parent line;
6. the chain has no commit with more than two parents.

When they all hold, `sync` does not rebase. It prints `OK: <branch> already contains <target> (R merge with main kept)`, and `land` fast-forwards as usual. In every other case the existing path runs unchanged. That includes a fresh session created from a `main` that has moved past an unstarted plan branch: `test_sync_onto_unstarted_plan_leaves_out_main_commits_it_contains` (`test_git_land.py` L620–L630) keeps its assertions.

**Merge mode in `task_gate.check_scope`.** When `MERGE_HEAD` exists, the changed paths and the patches given to `hygiene_findings` are both taken from the staged tree against the `merge-tree --write-tree HEAD MERGE_HEAD` result, conflicted paths included. They are not taken from the diff against `HEAD`. So lines that came only from `main` are neither scope-checked nor hygiene-checked. `plans:task --complete R<n>` runs before the commit, while `MERGE_HEAD` still exists, and its built-in scope check uses the same merge mode. When the task ID is a `main-conflict` entry, merge mode uses the group scope below.

**Acceptance in `verify_merge.py`.** A conflicted two-parent update merge is accepted only when all of these hold: its subject matches `{slug} R{n}:`; R{n} is a `main-conflict` entry in the plan at `Head`; its second parent is reachable from `Base`; and every path where its tree differs from the `merge-tree` result passes the group scope.

- **Group scope.** The Likely files are the union of the paths of every `main-conflict` entry in the plan at `Head`, checked or not. The deny entries are `scope_rules(plan at Head, R{n})`, which is the plan-wide Must not touch. A deny match fails.
- **Paths outside the group** only warn (`WARN scope:`), as in the existing R scope check, because a resolution can need a matching edit elsewhere. The verifier does not judge whether such an edit is right. `verify-implementation` does: its audit of the R merge reads every `WARN scope:` path and either accepts it in the review record or records a new R entry. T4's `verify-implementation` text says so.

**During implement.** `implement` never merges or refreshes `main` for a task. If a pending task cannot proceed without a change on `main`, it stops with an escalation (Needs your decision). Otherwise conflicts are found at the pre-audit refresh check in `verify-implementation`, after every task is complete. So the plan does not go to `verify-implementation` early.

### Interfaces and behaviour

- `pr_lane(root: Path) -> bool` runs `git cat-file -e refs/heads/main:.github/pr-evidence.json` and returns true on exit 0. A missing `main` branch or a missing file returns false. Any other Git failure raises `Blocked`, as other read helpers do. It checks only that the file exists. Malformed content is `verify_merge.py`'s concern.
- Pull-request-lane `land` refusal order: after `require_branch` and `ensure_branch` (which writes only a new `session/<name>` ref for a detached worktree), and before `session_branch`, sync, formatting, `mark_done` or any ref write. `<branch>` is the current branch after `ensure_branch`, and `<head sha>` is `git rev-parse HEAD`.
- `create_plan_branch(root, target)` in the pull-request lane: create `plan/<slug>` at `main` when `specification/plans/<slug>.md` is absent from `main` or present and not an archive receipt. Refuse, with the existing message style, when `specification/plans/archive/<slug>.md` exists on `main` or the path is an archive receipt. In the private lane the behaviour is unchanged. The first output line is `BLOCKED: …`, followed by `REMEDY: operator: …` with `<branch>` and `<head sha>` filled in from the session. The line ends with the post-merge update command `git -C <quoted primary checkout> pull --ff-only origin main`. Exit code 1.
- `_print_remedy` gains the `<qprimary>` placeholder alongside the existing ones. It is listed in the `Blocked` docstring and in `_print_remedy`'s docstring. Existing placeholders and their output are unchanged.
- `close_plan.py check|close --integrated …` in the pull-request lane: exit 1 with the `ValueError` text above on stderr, and no files changed. Without `--integrated`, closure behaves exactly as today (`on_plan_branch`).
- Handoff contents (reporting contract, under Needs your action):
  - Work without a plan (docs, request decisions): branch `<session branch>` at `<head sha>`, based on `main` at `<base sha>`, and `Plan: none` or the plan path.
  - Plan work after closure: `plan/<slug>` at `<head sha>`, with `Plan: <archived path> <verified hash>`.
  - Plan phases before closure (`create-plan`, `verify-plan`, `implement`): no pull-request handoff. The work lands on `plan/<slug>`, and `NEXT:` names the next phase, which syncs to `plan/<slug>`.
  - Refresh needed: `verify-implementation` stops before its audit and hands off four numbered steps, each run in the primary checkout:
    1. `git -C <primary> pull --ff-only origin main`.
    2. `git worktree add -b session/refresh-<slug>-<main short sha> <primary>/.worktrees/refresh-<slug>-<main short sha> main` (unique per refresh, so a second refresh never collides with an earlier worktree that `git:tidy` has not yet removed), which gives a clean session whose `HEAD` is `main`, as `pinned_session` requires.
    3. `bun run git:sync plan/<slug> --refresh-from-main --maintainer-approved --expect-plan <full plan oid> --expect-main <full main oid> --worktree <primary>/.worktrees/refresh-<slug>-<main short sha>`, with both object IDs read by the agent with `git rev-parse` and re-read by the maintainer just before running it.
    4. Reply "refreshed", or paste the `BLOCKED:` output. After "refreshed", the verifier runs `git:sync plan/<slug>` and audits at the new head. After a code-conflict `BLOCKED:`, it records one `main-conflict` R entry per path, and `NEXT:` is `implement`. An index-only conflict never blocks, because refresh reconciles it.

    `git:tidy` removes the merged refresh worktree later.
  - Either way, the maintainer pushes, opens the PR and merges per `docs/WORKFLOW.md` § Pull requests and merge evidence, then runs `git -C <primary checkout> pull --ff-only origin main` with the absolute path filled in.

## Specification changes

- [ ] `docs/WORKFLOW.md` § What agents do with Git, and what you do states both lanes, how a repository declares the pull-request lane, the maintainer's push/PR/merge jobs and the post-merge `git -C <primary checkout> pull --ff-only origin main` (needed because `git:sync main` rebases onto local `main`), and that ancestry through the merge commit proves integration with no log.
- [ ] `docs/WORKFLOW.md` § Pull requests and merge evidence replaces "The private `git:land` lane is unchanged" with the lane rule. It states the `Check:` URL rule and that closure happens on `plan/<slug>` before the PR.
- [ ] `docs/repository-settings-baseline.md` Part C records the run that GitHub reported for `static-checks` before and after retargeting (PR #4 and PR #5), with no duplicate runs, and points to the `Check:` URL rule.
- [ ] `AGENTS.md` § Git workflow (Target branch, Land, Integration, Clean-up) is lane-aware.
- [ ] `docs/WORKFLOW.md` § The plan lifecycle and § What agents do with Git state that in the pull-request lane `plan/<slug>` exists from authoring and every phase targets it. They also state that a plan reaches `main` in one pull request after closure.
- [ ] `docs/WORKFLOW.md` § Corrections, archives and in-flight branches states the pull-request-lane use of `--refresh-from-main`: why (strict `pr-checks`), who runs it (the maintainer), when, the four-step handoff, that `github:verify candidate` accepts the merge as an update merge, and that re-review follows. It also states the index auto-reconciliation and the R{n} code-conflict route, and that `implement` never merges `main` for a T task. The existing refresh text for older workflow plans stays.

## Implementation tasks

### T1 — Lane detection and pull-request-lane refusals in git_land

- **Depends on:** None
- **Risk:** needs care — the shared Git wrapper, which every session uses. The private lane must not change.
- **Likely files:** `global-skills/implement/scripts/git_land.py`, `global-skills/implement/scripts/test_git_land.py`
- **Must not touch:** `templates/github/` — T6 and T7; `global-skills/verify-implementation/` — T2
- **Implementation:**
  - Add `pr_lane` as specified.
  - In `land`, refuse target `main` in the pull-request lane as decided, before any write, whatever the values of `approved`, `final` and `cleanup`.
  - Add the `<qprimary>` remedy placeholder as specified.
  - Refuse the pinned publication path (`publish_plan` and its `--ff-only`/`--from-plan` dispatch) the same way.
  - Add the stale-`main` `NOTE:` to `sync` for target `main` and for `--create` of a plan branch.
  - Relax `create_plan_branch` in the pull-request lane as specified.
  - Change nothing else: `record_integrations`, `read_integrations`, `plan_integrated`, `tidy`, `_assess` and `_cleanup` keep their code.
  - Add fixtures that commit `.github/pr-evidence.json` (content `{"version": 1, "required_checks": [], "optional_checks": []}`) on `main`. Reuse `Fixture` and `PlanFixture`.
- **Acceptance criteria:**
  - [ ] Pull-request lane: a session with a specification-only commit and one with a non-specification commit both get `BLOCKED:` and a `REMEDY: operator:` line, with and without `--maintainer-approved`. The line names the branch and head SHA and ends with `git -C <the fixture's primary checkout, shell-quoted> pull --ff-only origin main`. The `main` ref, the target worktree and the integration log are unchanged.
  - [ ] Pull-request lane: `--ff-only --from-plan` publication is refused the same way, naming the `--from-plan` branch and `--expect-plan`, and no ref moves.
  - [ ] Pull-request lane, detached worktree: `git:land main` creates the `session/<name>` branch, then refuses with that branch named in the remedy, and `main` does not move.
  - [ ] Pull-request lane: `git:sync plan/<slug> --create` creates `plan/<slug>` at `main` when the plan file is absent from `main`. It is refused when `specification/plans/archive/<slug>.md` is on `main`. In the private lane, a missing plan file is still refused (existing test unchanged).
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
    - A `../`-heavy link that resolves outside the scanned root but ends in `specification/plans/archive/x.md` is still reported as an `archive-link`. Assert that an `archive-link` finding for that line is among the findings; a `broken-link` finding for the same line may also appear.
  - **End-to-end case in `test_close_plan.py`:**
    - Use the existing closure fixture.
    - Cite the plan from `docs/a.md` and `specification/README.md` before closure.
    - Run `close`, then load `templates/public-release/scan_root.py` by path with `importlib.util.spec_from_file_location`. `test_close_plan.py` imports its siblings by module name, and `scan_root.py` is not on its path.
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
- **Likely files:** `AGENTS.md`, `global-skills/verify-implementation/SKILL.md`, `global-skills/implement/references/reporting.md`, `global-skills/implement/SKILL.md`, `global-skills/create-plan/SKILL.md`, `global-skills/create-plan/references/pending-intake.md`, `global-skills/create-plan/references/delegated-phase.md`, `global-skills/verify-plan/SKILL.md`, `global-skills/verify-plan/references/delegated-phase.md`, `global-skills/finalise-plan/SKILL.md`, `docs/WORKFLOW.md`, `global-skills/implement/scripts/test_workflow_pointers.py` — only if a pinned phrase must change, never a budget
- **Must not touch:** `CLAUDE.md` — a symlink to `AGENTS.md`; `templates/` — consumer templates are out of scope; `global-skills/verify-plan/scripts/review_gate.py` — `check-handoff` already takes `--target`
- **Implementation:** The text also describes T6 and T7's refresh and conflict behaviour. The plan branch reaches `main` only as a whole, so that text never goes live before the code. Each change is one lane clause. The lane test is `.github/pr-evidence.json` on `main`, and detail goes in `docs/WORKFLOW.md`.
  - **`AGENTS.md` § Git workflow:** `AGENTS.md` has 28 bytes free, so shorten existing wording to make room. Change these bullets:
    - **Target branch:** in the pull-request lane, a plan targets `plan/<slug>` from authoring, created with `git:sync plan/<slug> --create`. Other work stays on the session branch for a pull request.
    - **Land:** in the pull-request lane, `git:land main` is refused. Hand off the branch and head.
    - **Integration:** in the pull-request lane, the maintainer merges `plan/<slug>`'s pull request after closure, and refreshes it with `--refresh-from-main` when `main` has moved.
    - **Clean-up:** `git:tidy` proves integration by ancestry.
  - **`create-plan/SKILL.md` step 10 and `verify-plan/SKILL.md` step 9:** in the pull-request lane, the target is always `plan/<slug>`. `create-plan` syncs with `--create`. Both land on `plan/<slug>`, never on `main`.
  - **`create-plan/references/delegated-phase.md` L10 and `verify-plan/references/delegated-phase.md` L8:** land on the coordinator's target, which is `plan/<slug>` in the pull-request lane.
  - **`create-plan/references/pending-intake.md` L9:** in the pull-request lane, the decision commit stays on the session branch and is handed off for a pull request, with `Plan: none`. The primary-holds-`main` and fast-forward checks apply to the private lane only. The pull request's strict up-to-date rule serialises competing decisions. After the merge and the maintainer's pull, the first-decision check runs on `main` in the next intake session.
  - **`finalise-plan/SKILL.md` step 1 (L51–L56):** in the pull-request lane, the shared target is always `plan/<slug>`. Before the first phase, create it with `bun run git:sync plan/<slug> --create` if it is missing. `check-handoff --target plan/<slug>` is unchanged.
  - **`implement/SKILL.md`:**
    - L29: in the pull-request lane the branch already exists, so `--create` is a no-op.
    - Add: a T task never merges or refreshes `main`, and a task blocked on a change in `main` escalates.
    - Add: unchecked R entries with symbol `main-conflict` are done together. Run one `git merge --no-ff --no-commit main` in the session, resolve, check scope with the lowest ID, run `--complete` for each entry, commit as `{slug} R<lowest>: resolve conflicts with main`, then land on `plan/<slug>`. Point to WORKFLOW.
  - **`verify-implementation/SKILL.md`:**
    - Closing mode, pull-request lane, before the audit: if local `main` is not an ancestor of `plan/<slug>`, stop and hand off the refresh steps.
    - If the maintainer reports `BLOCKED: Refresh merge conflicts in <paths>`, record one `main-conflict` R entry per path (shape in § Conflict handling) as a changes-requested finding. The next step is `implement`.
    - When auditing a `main-conflict` R merge, check the index against the Mixed-conflicts rule and accept or record a new R entry for every `WARN scope:` path. One short clause in the skill; the detail goes in WORKFLOW, so the byte budget holds.
    - After closure lands on `plan/<slug>`, hand off `plan/<slug>` at its head for a pull request in place of the integration request.
    - Point to WORKFLOW for both.
  - **`reporting.md`:**
    - L84: give both lanes' handoffs and the refresh handoff.
    - G2 (L103): add a pull-request-lane line. `git:land main` is refused, so hand off the branch.
    - L48 example: unchanged.
  - **`docs/WORKFLOW.md`:**
    - Apply the Specification changes items for the lane rule, the plan branch from authoring, closure timing and refresh.
    - Add the maintainer jobs: push, open the PR, merge with evidence, then `git -C <primary checkout> pull --ff-only origin main`, with the reason that `git:sync main` rebases onto local `main`.
- **Acceptance criteria:**
  - [ ] Every file above names the lane test or links to the WORKFLOW section that does. None tells an agent in the pull-request lane to run `git:land main`, to ask for `--maintainer-approved` for a land on `main`, or to target `main` for plan work.
  - [ ] A plan's `NEXT:` lines in the pull-request lane name phases that sync to `plan/<slug>`.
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

### T6 — Index reconciliation in refresh and the verifier, with an end-to-end refresh test

- **Depends on:** T1
- **Risk:** needs care — this extends what the merge verifier accepts
- **Likely files:** `global-skills/verify-plan/scripts/plan_index.py`, `global-skills/verify-plan/scripts/test_plan_index.py` — new, `global-skills/implement/scripts/git_land.py`, `global-skills/implement/scripts/test_git_land.py`, `templates/github/verify_merge.py`, `templates/github/test_verify_merge.py`
- **Must not touch:** `templates/github/evidence.py` — grammar unchanged; `global-skills/verify-implementation/` — closure unchanged
- **Implementation:**
  - Add `plan_index.reconcile` as specified in § Conflict handling, with unit tests in a new `global-skills/verify-plan/scripts/test_plan_index.py`, which `skills:test` discovers. Cover: replace in place, append when absent, raise on another row changed, raise on an unparsable table.
  - In `refresh_from_main`, at the `merge.returncode` branch (L803–L811): run `merge-tree --write-tree --name-only`. If the conflicted paths are exactly `specification/plans/README.md`, build the reconciled tree; otherwise raise `Blocked` as decided. The plan, receipt and row checks stay after it.
  - In `verify_merge.check_plan` (L348–L365): when `merge-tree` reports conflicts only on the index, compare the commit tree with the reconciled tree. Load `plan_index` through `load_plan_modules`. Pass prints `PASS update-merge: <short> reconciles specification/plans/README.md`.
  - **End-to-end test** in `test_git_land.py` (`PinnedTests`, L1129–L1150 helpers, with a fixture whose plan passes `plan_at`, as `PlanFixture` L881–L904 builds):
    - Add the `BASE_FILES` content (`.github/pr-evidence.json`, `.github/MAINTAINERS`, `.github/CODEOWNERS`) on `main`.
    - Run a refresh: (a) with `main` advanced by an unrelated commit; (b) with `main` adding another plan's index row next to this plan's row.
    - After each, run `templates/github/verify_merge.py candidate` by absolute path, with evidence whose `Base` is `main`, whose `Head` is the refreshed tip, whose `Plan:` line uses the fixture's verified hash and whose `Review:` is at `Head`.
- **Acceptance criteria:**
  - [ ] Case (a) prints `OK: refreshed`. The new tip's first parent is the old tip and its second is `main`. `candidate` exits 0.
  - [ ] Case (b) refreshes without a conflict. The new index has main's rows plus this plan's row unchanged, and `candidate` exits 0.
  - [ ] Case (b) also passes when the fixture plan is already closed: archived path, archived index row, `Plan:` set to the archive path.
  - [ ] `reconcile` raises when the plan side changed another plan's row. Refresh then reports `BLOCKED` and `plan/<slug>` does not move.
  - [ ] `verify_merge` fails `update-merge` for an index-conflicted merge whose README differs from the reconciliation by one byte, or that changes any other path.
  - [ ] Existing update-merge tests (`test_verify_merge.py` L521–L572) pass unchanged.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

### T7 — Code-conflict resolution through a reviewed R merge

- **Depends on:** T6
- **Risk:** needs care — conflict resolution is the one place where a merge carries authored content
- **Likely files:** `global-skills/implement/scripts/git_land.py`, `global-skills/implement/scripts/test_git_land.py`, `global-skills/implement/scripts/task_gate.py`, `global-skills/implement/scripts/test_task_gate.py`, `templates/github/verify_merge.py`, `templates/github/test_verify_merge.py`
- **Must not touch:** `global-skills/verify-plan/scripts/plan_structure.py` — reuse `scope_rules` as it is; `templates/github/evidence.py`
- **Implementation:**
  - Refresh: on a conflict in any path other than the index, raise `Blocked` with the decided message, listing the conflicted paths, and the `decision` remedy. The ref and session do not change.
  - Add the R-merge fast path to `sync` exactly as in § Conflict handling, with all six conditions. It applies only in the pull-request lane and only to `plan/<slug>` targets; `main`, session targets and the private lane are unchanged.
  - Refresh lists every conflicted path in `BLOCKED:`, the index included when code paths also conflict (§ Conflict handling, Mixed conflicts).
  - `task_gate.check_scope` merge mode as decided, including the group scope for `main-conflict` IDs. `main-conflict` entries are found by their symbol in `scope_rules` output or by parsing `## Review fixes` with the same regex; `plan_structure.py` is not changed. Without `MERGE_HEAD`, the behaviour is byte-identical.
  - `verify_merge.check_plan`: accept a conflicted two-parent commit under the main-conflict group rule in § Conflict handling. These fail `update-merge`: an R ID that is unknown or not `main-conflict`, or a non-R subject. A resolution path that matches the plan-wide Must not touch fails `scope`. Print `PASS update-merge: <short> resolves conflicts under R{n}` and any `WARN scope:` lines.
  - **End-to-end test** in `test_git_land.py`:
    - Use a fixture plan in `implemented` whose plan-wide **Must not touch:** is `` `locked.txt` ``.
    - Make `main` and the plan branch each edit the same line of `src.txt` and of `other.txt`.
    - Assert that refresh is `BLOCKED` and names both paths.
    - Add ``- [ ] **R1** \``src.txt\` \`main-conflict\` — …``and``- [ ] **R2** \`other.txt\` \`main-conflict\` — …``in a``{slug} review:` commit.
    - In a session synced to `plan/<slug>`, run `git merge --no-ff --no-commit main` and resolve both files.
    - Run `task_gate` check-scope for R1 (`SCOPE OK`, no warning for `other.txt`) and `--complete` for R1 and R2.
    - Commit `{slug} R1: resolve conflicts with main`.
    - Run `git:land plan/<slug>` and assert it fast-forwards with the merge commit intact (two parents).
    - Run `verify_merge.py candidate` by path with `Base` as `main` and `Head` as the plan tip. Assert exit 0.
  - **Negative tests:**
    - In `verify_merge`, the same merge with subject `{slug} T1:` fails, and so does one with subject `{slug} R3:` where R3 is an ordinary (non-`main-conflict`) entry.
    - A resolution that also edits `locked.txt` fails `scope` in both `task_gate` and `verify_merge`.
    - Check-scope in merge mode does not report main's own changed paths, and `hygiene_findings` ignores lines that came only from `main`.
    - `git:land plan/<slug>` still blocks, through the existing `own_upstream` refusal, in three cases: the same merge with subject `{slug} T1:`; an R-subject merge whose second parent is an unrelated branch not reachable from `main`; and an R-subject merge naming an R ID that is absent from `## Review fixes` or is not `main-conflict`. `plan/<slug>` does not move in any of them.
    - A session with no merges takes the existing sync path, and the existing `test_sync_onto_plan_*` tests pass unchanged.
    - **Fast-path negatives**, each asserting that the output lacks `already contains` and, where `land` runs, that `plan/<slug>` does not move:
      - Pull-request lane: `main` gains a commit after `plan/<slug>` is created, and a fresh session is created from `main` with no R merge. `sync plan/<slug>` takes the existing path and leaves `HEAD` at the plan tip, as `test_sync_onto_unstarted_plan_leaves_out_main_commits_it_contains` asserts for the private lane.
      - Pull-request lane: the same session also contains a qualifying R merge, but the chain still has one of main's own single-parent commits on it (condition 5). The existing path runs.
      - Private lane (no `.github/pr-evidence.json` on `main`): the qualifying R merge from the end-to-end test takes the existing path, and `land` blocks through `own_upstream`.
    - `test_sync_onto_unstarted_plan_leaves_out_main_commits_it_contains` and the other existing `test_sync_*` tests pass unchanged.
    - **Mixed conflict:** `main` and the plan branch also edit adjacent rows of `specification/plans/README.md`. Refresh is `BLOCKED` and lists `specification/plans/README.md` with the code paths.
- **Acceptance criteria:**
  - [ ] All the cases above pass, and existing `test_task_gate.py` and `test_verify_merge.py` tests pass unchanged.
  - [ ] `implement` never merges `main` for a T task. T4's text says so, and that a task blocked on `main` escalates. T4 also says `implement` recognises a conflict fix by the `main-conflict` symbol and does the whole group in one merge.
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
  - Bootstrap: this plan was written before its own rule existed, on session branch `worktree-pull-request-only-main`. The current `create_plan_branch` refuses to create a plan branch before the plan is on `main`. So this plan reaches `main` through its own pull request first, and `implement` then creates `plan/pull-request-only-main` from `main` as today. Its implementation and closure go in a second pull request. Plans written after T1 and T4 follow the new rule.
  - A refresh after closure still reconciles the index, because `reconcile` keys rows by file name and the archived row keeps that name. T6 covers this by refreshing an archived fixture plan in case (b) as well as an `implemented` one.
  - A refresh after the final review changes `Head`, so a new review at the new head is needed (§ Re-review). Refreshing before the audit keeps that rare. Owner: maintainer.
  - In the pull-request lane, sessions for work without a plan never land, so `--final` is not set. `git:tidy` falls back to the merged-and-idle rules. Owner: maintainer, by archiving app sessions.

## Escalations

None.

## Review fixes

None.
