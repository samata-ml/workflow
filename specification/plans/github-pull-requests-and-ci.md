# GitHub pull request verification and integration evidence

**Status:** ready-for-review | **Updated:** 2026-12-19T23:00:11Z
**Authors:** Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | **Created:** 2026-11-15T13:42:27Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/github-pull-requests-and-ci.md](history/github-pull-requests-and-ci.md)

## Goal

**Current behaviour:** The private workflow relies on local branch ancestry, recorded integration and task/closure wrappers. The earlier PR/CI stub proposes linear history, while the V1 review contract requires preserved task commit IDs.

**Target behaviour:** Repositories can verify fork PRs without credentials and reproduce the evidence for a merge from an independent clone.

**Why:** Contributors get ordinary GitHub PRs, with review and integration evidence that survives branch deletion.

## Scope

**In scope**

- Read-only PR CI templates and caller examples, committed-range task checks, exact-revision review and merge proof, and protected-branch setup.
- Phase-1 static checks that never run contributor code, the untrusted-trigger rules for every PR workflow, a DCO check, code-owner protection for the check surface, the `PASS`/`FAIL`/`NOT RUN` evidence grammar and the organisation ruleset that requires the hub's static workflow.

**Out of scope**

- App Cloudflare deployment, shared issue and PR form copy, the public repository cut, a general-purpose CI generator and a replacement for private Git wrappers.
- The repository settings baseline and its audit, which [public-repository-hardening.md](public-repository-hardening.md) plans, and the wording of the DCO policy, which governance owns once published.

**Constraints and invariants**

- Preserve local verification and closure for private preparatory work.
- Keep publishing isolated from PR verification; only a protected default-branch revision can drive a separately authorised publishing trigger.
- Reuse accepted local checks for commit grammar and scope. Avoid requiring current private files in public consumer checks.
- Implement in `samata-ml/workflow` after its root cut, never in the legacy hub. In phase 1 of the V1 cut repositories have no governance lock or conformance check; phase 2 adds both through ordinary PRs.
- Untrusted code runs only under `pull_request`, with `permissions: {}` at workflow level, no secrets, no `pull_request_target` fork checkout, no self-hosted runners and read-only caches. Dependency installs are lockfile-strict with lifecycle scripts disabled. A run that collects zero tests, or whose checker crashes or times out, fails.
- Static checks never execute contributor code. On the GitHub Team plan, which the maintainer adopted on 2026-12-19, an organisation ruleset requires the hub's static workflow, pinned by full SHA, so a PR cannot edit or skip it.
- A DCO is required (maintainer decision of 2026-12-19). Every commit in a PR whose author is not a listed maintainer carries a `Signed-off-by:` trailer by its human author. Agents never add one. GitHub-generated merge commits are skipped. The policy wording belongs to governance once published.
- Changes to the check surface need a code-owner review: `.github/workflows/`, build and test scripts, package manifest scripts, `AGENTS.md`, `CLAUDE.md`, `.mcp.json`, `.claude/`, `.codex/`, `.gemini/` and the deletion of an existing test.

## Required reading

- [Workflow guide](../../docs/WORKFLOW.md) for local provenance and scope; [governance pin](governance-repository-bootstrap.md) and [community templates](community-health-templates.md).
- The existing CI/CD request, which remains open for a separate intake decision.

## Codebase context

- `global-skills/implement/scripts/task_gate.py` around line 534 checks working-tree task scope. `global-skills/verify-implementation/scripts/close_plan.py` around lines 50 and 148 validates task subjects and local integration.
- Reuse `test_task_gate.py`, `test_close_plan.py` and `test_fix_provenance.py` for private regressions. Existing partial-staging coverage is in `global-skills/implement/scripts/test_pre_commit_hook.py`.
- **Web guidance and visual reference:** N/A — this plan changes repository tooling or release documentation.
- **Domain skills:** None. Sibling owners select skills for their product changes.

## Technical decisions

| Decision             | Chosen approach and rationale                                                                                                                                                                                                                                                                                                                                          | Rejected alternative / trade-off                                                                                                                    |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| History              | Use GitHub merge commits and verify the two parents against the reviewed base and head.                                                                                                                                                                                                                                                                                | Squash or rebase changes the reviewed task IDs.                                                                                                     |
| Checks and authority | Use full-SHA action pins, read-only fork checks and a fresh independent review recorded in the PR. From phase 2, product rulesets also require the dedicated check from the [conformance gate](v1-conformance-gate.md). The maintainer makes the merge decision and passes the expected head SHA.                                                                      | Requiring a second GitHub approval account would deadlock a single-maintainer repo. A session report is independent evidence, not a second account. |
| Rollout              | Repositories can adopt read-only CI independently of switching to PR-only integration.                                                                                                                                                                                                                                                                                 | Binding hosted beta deployment to the shared PR cut would delay testers.                                                                            |
| Static checks        | Run a hub workflow on every PR that checks changed files without executing them: workflow audit (`zizmor`), hidden Unicode (format and control characters, bidirectional overrides, tag characters, variation selectors), full-SHA pins for actions and reusable workflows, digest pins for container images, and the DCO. Require it through an organisation ruleset. | A check defined in each repository's own workflow could be changed by the PR it judges, leaving phase 1 on review alone.                            |
| Evidence grammar     | The PR evidence matrix reports each check as `PASS`, `FAIL` or `NOT RUN`. A `NOT RUN` needs a reason and never counts as a pass.                                                                                                                                                                                                                                       | Free-text evidence lets a skipped check read as green.                                                                                              |
| Fork approval        | Require approval for all outside contributors, not only first-time ones.                                                                                                                                                                                                                                                                                               | First-time-only approval is bypassed by one harmless merged commit.                                                                                 |

### Interfaces and behaviour

Record owning issue, approved plan revision where applicable, reviewed base and head full SHAs, governance pin (or `not yet adopted` while the repository has no `governance.lock.json`), test run links and independent reviewer/session evidence. Required checks run on untrusted PR input with no secrets and checkout credentials disabled. The caller's native checks stay the authority for its stack. For task work, validate the committed range against task paths, T/R subjects and approved scope. On movement of base or head, reverify the pair and re-review changed content. Validate the merged commit on the first-parent default-branch history and compare both parents from a fresh clone. The first root is the explicit bootstrap exception. Configure PRs, up-to-date branches, passing checks and resolved conversations before accepting contributions. Disable auto-, squash- and rebase-merging. The evidence matrix lists every required check as `PASS`, `FAIL` or `NOT RUN` with a reason for each `NOT RUN`. The verifier fails a missing row and treats `NOT RUN` as not passing.

## Specification changes

- [ ] `specification/README.md` links the public PR evidence procedure and retains the private lane's existing index and citations.

## Implementation tasks

### T1 — Provide fork-safe verification and ruleset templates

- **Depends on:** None
- **Risk:** needs care — separate untrusted jobs from privileged triggers
- **Likely files:** `.github/`, `templates/github/`, `scripts/github/`, `tests/`, `docs/WORKFLOW.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Provide a hub workflow and standalone caller examples for workflow/governance checks and existing repository verification. Use stable job names, zero publish secrets on PR jobs, action pins and checkout credential persistence disabled. Document required check origin, first-root setup and reviewer authority. Reuse the read-only build interface from the migration's handoff for the live cut when it exists. Until then callers use their native verification. Add the static workflow, the DCO check, a `CODEOWNERS` template covering the check surface and the organisation ruleset instructions. Document the outside-contributor approval setting. Verify each GitHub behaviour the templates rely on (the `pull_request_target` default, required workflows in organisation rulesets on the Team plan) against GitHub's own documentation and record the result.
- **Acceptance criteria:**
  - [ ] Static and disposable fork fixtures show read-only PR jobs and distinct privileged triggers. Required job names and paths are stable. Existing app and library gates are represented in caller examples without replacing local commands.
  - [ ] A maintainer can activate and test protection on a disposable destination before accepting PRs.
  - [ ] Static fixtures show that a workflow with template injection, a changed file with a bidirectional override or tag characters, an action, reusable workflow or image without an immutable pin, and a commit without a human `Signed-off-by:` each fail the static workflow, and that a clean change passes. The static workflow executes no file from the PR.
  - [ ] A fixture run that collects zero tests, or whose checker crashes, fails. A PR that changes the check surface cannot merge without a code-owner review.
- **Verification:** `bun run verify`, `bun run plans:check`, and a disposable fork and settings fixture.
- **Progress:** [ ] Not started

### T2 — Prove scope, review and the exact GitHub merge

- **Depends on:** T1
- **Risk:** needs care — fresh-clone replay and legacy evidence
- **Likely files:** `scripts/github/`, `tests/`, `package.json`, `global-skills/implement/`, `global-skills/verify-implementation/`, `docs/WORKFLOW.md`, `specification/README.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Add the committed-range and merge verifier with a replayable Git fixture and document SCRIPT-01–07 applicability for the new command. Use the governance plan's verified pin interface once a repository has a lock, and adapt only the public lane. Exercise valid T/R provenance and preserve private branches, evidence and current wrappers. Parse the evidence matrix with its `PASS`/`FAIL`/`NOT RUN` grammar.
- **Acceptance criteria:**
  - [ ] A reviewed candidate merges with exact reviewed parents and can be reverified after its head branch is deleted.
  - [ ] Wrong parent or default-branch ancestry, stale review, failed check, scope or governance mismatch, and history rewriting fail. The local closure and provenance suite remains unchanged in behaviour.
  - [ ] A repository without a governance lock records `not yet adopted` and passes. One with a lock fails when the evidence omits or mismatches its pin.
  - [ ] Evidence with a missing row, a `NOT RUN` without a reason, or a `NOT RUN` presented as a pass fails verification.
- **Verification:** `bun run verify`, `bun run plans:check`, and replayed merge and rejection fixtures.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, relevant registered commands pass, and evidence is recorded against the exact revision.
- [ ] Specification changes match delivered behaviour. No unintended paths changed.
- [ ] Reuse existing fixtures and add focused cases for the failure modes specified in the tasks. Browser accessibility is owned by the app.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** Implementation consumes the independently reviewed governance verifier contract, which activates in phase 2. Live container and single-maintainer protections are verified at each cut.
- **Non-blocking:** The existing legacy CI/CD request needs a separate disposition. Independent CI activation is reflected here. Its rebase-and-merge choice conflicts with the preserved SHA contract, and its broader generator and tiering require a separate decision.
- **Non-blocking:** The DCO check exempts commits authored by a listed maintainer, because agents commit in the maintainer's checkout and must not add the maintainer's sign-off. This exemption is proposed here, and a reviewer can overturn it.
- **Non-blocking:** The research behind the static checks cites GitHub dates and features that this plan has not verified. T1 verifies each one against GitHub's documentation before relying on it.

## Escalations

None.

## Review fixes

None.
