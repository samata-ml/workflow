# History: GitHub pull request verification and integration evidence

**Plan:** [../github-pull-requests-and-ci.md](../github-pull-requests-and-ci.md)

## Implementation and verification log

| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| ---------- | ---- | ------------- | ----------------------------- |
| —          | —    | —             | Not started                   |

## Plan review history

| Reviewed (UTC) | Agent (model) | Decision | Findings |
| -------------- | ------------- | -------- | -------- |
| 2026-12-20T20:33:28Z | Claude Code (claude-opus-5-5) | changes-requested | BLOCKER: bun run verify discovers only global-skills/*/scripts/test_*.py and templates/public-release/test_*.py (package.json verify, run_skill_tests.py, run_release_tests.py), so T1/T2 tests under tests/ or scripts/github/ never run; name the test location or the discovery/command registration. BLOCKER: T1 live criteria (disposable fork, settings fixture, code-owner merge block, maintainer activation) need pushes and settings changes an implementer may not make; split local fixtures from a maintainer-run rehearsal with a named HUMAN.md item and evidence form. BLOCKER: DCO maintainer exemption names no identity field or list source; commit author email is spoofable and a list read from the PR head lets a contributor exempt itself; define human Signed-off-by matching (author name/email). BLOCKER: required code-owner review deadlocks the sole maintainer, who cannot approve own PRs touching .github/workflows/ or AGENTS.md; decide bypass actor or scope. BLOCKER: evidence location and verifier interface unspecified: PR body via API vs committed file (a fresh clone has no PR data), source of the required-check list for missing rows, command name, CLI, exit codes and package.json script. Non-blocking: check_scope is task_gate.py:535 not 534; CODEOWNERS cannot express test deletion; ownership overlap with public-repository-hardening and docs/repository-settings-baseline.md part C; v1-conformance-gate supersession of the static workflow not stated; zizmor version pin; Team-plan required-workflow rule has no fallback if T1 disproves it. |

## Change log

| When (UTC)           | Change                             | Reason                                                                                                                                                                         |
| -------------------- | ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 2026-12-18T11:32:33Z | Extracted plan                     | Expand the earlier PR/CI stub with the V1 organisation plan and preserve independently deployed app CI.                                                                        |
| 2026-12-19T18:13:42Z | Invalidated approval               | Governance pin and conformance check become phase-2 requirements; phase-1 repositories record them as not yet adopted                                                          |
| 2026-12-19T18:13:51Z | Phase-2 governance and conformance | Evidence records `not yet adopted` without a governance lock; the conformance check is required from phase 2; implemented in the new hub.                                      |
| 2026-12-19T22:12:45Z | Invalidated approval               | Research review: add untrusted-trigger rules, phase-1 static checks, DCO, NOT RUN evidence grammar and check-surface ownership                                                 |
| 2026-12-19T22:17:17Z | Research review revision           | Added untrusted-trigger rules, phase-1 static checks through a Team organisation ruleset, the DCO, check-surface code-owner review and the PASS/FAIL/NOT RUN evidence grammar. |
| 2026-12-19T22:57:36Z | Invalidated approval               | Decouple the Dev Container migration: its evidence is reused when it exists, not required                                                                                      |
| 2026-12-19T22:59:59Z | Dev Container decoupled            | The Dev Container evidence is reused when it exists and is no longer required.                                                                                                 |
| 2026-12-20T20:45:18Z | Review fixes: changes requested 2026-12-20T20:33:28Z | Tests move to `templates/github/` with a registered `github:test` runner in `verify`; live checks become a maintainer rehearsal item in `specification/HUMAN.md`; DCO exemption needs a listed PR opener (event payload) and a listed author email, with `.github/MAINTAINERS` read from the base SHA and exact `Signed-off-by:` matching (maintainer decision 2026-12-20); code-owner review in its own ruleset with a logged maintainer PR-only bypass (maintainer decision 2026-12-20); evidence in the merge commit message, verified offline by `github:verify candidate|merge|history` against `.github/pr-evidence.json` at base (maintainer decision 2026-12-20). Non-blocking fixes: L535 citation, test files code-owned, Part C ownership, conformance supersession, `zizmor` hash pin, Team-plan fallback, emoji allowance in Markdown, governance verifier dependency removed. |
