# Maintainer-owned conformance repository and release gate

**Status:** ready-for-review | **Updated:** 2026-12-19T22:18:32Z
**Authors:** Codex (GPT-6), Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-18T11:32:33Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/v1-conformance-gate.md](history/v1-conformance-gate.md)

## Goal

**Current behaviour:** Product checkouts carry their own unit tests and workflow definitions. Those files can change in the same PR as product code and cannot supply independent proof by themselves.

**Target behaviour:** A separately protected `samata-ml/conformance` repository owns the independent tests, verification policy and trusted result. GitHub requires that result for covered PRs, and the V1 publication path requires it for the exact release commit and artefact. It activates in phase 2 of the V1 cut: before the app cut, and on `samata-ml/web-ml` for releases after its phase-1 cut.

**Why:** A candidate cannot certify itself by changing tests or its local workflow. Maintainers can still review and evolve public contracts and their tests deliberately.

## Scope

**In scope**

- A maintainer-owned conformance repository, a minimal independent contract suite for app and web-ml, SHA-bound merge policy and release enforcement, proof-of-enforcement fixtures, and a maintainer runbook.
- A static stage that executes no candidate code, and rule messages bound to governance principle IDs.

**Out of scope**

- Replacing product unit/E2E suites, granting agent write access, adding retroactive requirements to the published datasets tag, and claiming that conformance establishes absence of malicious behaviour.
- A private holdout suite and agent-side automation, which stay in the backlog until real evidence of test gaming appears.

**Constraints and invariants**

- Keep the conformance suite public and independently reproducible with synthetic fixtures. Only human maintainers may write or merge its tests and policy or change the rulesets, approved pins and app credentials. Coding agents may read and run public tests and suggest a change through an issue.
- `samata-ml/conformance` is public with pull requests disabled or limited to collaborators, signed commits and a ruleset that only the maintainer can change. Candidate execution runs on ephemeral GitHub-hosted runners only.
- On the GitHub Team plan, an organisation ruleset can require the conformance status once for every covered repository, with the dedicated App as the expected source. Verify that behaviour on a disposable repository first.
- The trusted source, expected check context and approved suite revision are selected outside product candidates and remain unavailable to guest code. Keep existing independent review, protections and checks.
- Implement in `samata-ml/workflow`, never in the legacy hub. The maintainer decided on 2026-12-19 that the first `web-ml` cut does not wait for this gate.

## Required reading

- [GitHub PR/CI](archive/github-pull-requests-and-ci.md), V1 cut, and [GitHub required status checks and expected source](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging).

## Codebase context

- App and library owners have existing build and contract verification. Candidate-side jobs and artifacts can change with a PR, so this trust boundary needs a separately controlled gate and a live fork fixture.
- GitHub public-repository rulesets support requiring a status from a specific installed GitHub App. A product job with the same display name cannot substitute for that App.
- **Web guidance and visual reference:** N/A — this plan changes repository tooling or release documentation.
- **Domain skills:** None. Sibling owners select skills for their product changes.

## Technical decisions

| Decision         | Chosen approach and rationale                                                                                                                                                                                                                                                          | Rejected alternative / trade-off                                                                                              |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| Gate identity    | Require one named conformance status from a dedicated maintainer-controlled GitHub App configured as the expected source. Mint and use its token only in the trusted control plane.                                                                                                    | A generic GitHub Actions check name or product-owned workflow file alone cannot prove source identity.                        |
| Initial contract | Check a clean app build's privacy/network contract and a small browser import/train/save/reopen journey. Check library package exports, representative worker/WASM execution and release integrity. Keep expected assertions and verdict in the conformance harness.                   | Mirroring the entire unit suite creates ownership and maintenance overhead.                                                   |
| Release gate     | Keep credentials and publisher configuration in the trusted lane. Verify conformance for the exact releasable default-branch SHA and digest before granting the publish step.                                                                                                          | An approved PR result alone cannot validate a newly produced merge revision or substituted artifact.                          |
| Static stage     | Run zero-execution checks first: hidden-Unicode scan, workflow audit, pin verification, dependency review and check-surface changes. Add Conftest or Semgrep rules where a governance principle is machine-checkable. Each message names its principle ID and the remediation command. | Running contributor code before static checks widens the attack surface, and a rule without an ID cannot be traced to policy. |
| Traceability     | A principle amendment is incomplete until its conformance rule ships, and a rule is incomplete until governance's traceability table names it.                                                                                                                                         | Natural-language principles alone are soft context.                                                                           |

### Interfaces and behaviour

The trusted policy resolves the target repository, current PR base and candidate head or GitHub test-merge SHA, approved full suite SHA and required profile. The conformance harness obtains candidate inputs by immutable identity, runs them on a disposable isolated worker with zero secrets, no write access to suite assets, no persisted credentials, limited declared network and no shared trusted runner or cache. The trusted oracle owns assertions and verdict; refuse status or result records supplied by product workflows or candidate subprocesses. Keep the GitHub App's credentials, status posting and deployment authority outside the guest. Record target, selected SHA, base/head, suite SHA, profile, verdict and artefact digest where published. On base or head movement re-check the new pair. For CD rerun or verify fresh evidence for the actual protected commit and digest, then hand off only the approved artifact to the trusted publisher. Missing, skipped, timed-out, forged or stale results fail closed. The static stage runs first, and any failure stops the run before candidate code executes. A run that collects zero tests, or whose checker crashes, fails.

## Specification changes

- [ ] `specification/README.md` documents conformance ownership, coverage and the required check trust boundary.
- [ ] `specification/HUMAN.md` records human-owned GitHub settings and publishing authority.

## Implementation tasks

### T1 — Provide the conformance repository brief and maintainer bootstrap

- **Depends on:** None
- **Risk:** needs care — separate repository write and release authority
- **Likely files:** `docs/conformance.md`, `templates/conformance/`, `tests/`, `specification/README.md`, `specification/HUMAN.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Write the exact maintainer entry point for an empty conformance repository, branch and tag protection, human-only write and merge identities, scope of App installation and secrets, suite version review and policy rollback. Provide an acceptance checklist and synthetic fixtures. The human conformance maintainer imports and authors the actual protected tests and workflow; coding agents may write only this hub's guidance and synthetic fixtures. The brief also covers disabling or restricting pull requests on the repository, signed-commit enforcement and the organisation ruleset that requires the conformance status.
- **Acceptance criteria:**
  - [ ] A maintainer can create a protected repo, select the approved suite SHA and review the change trail. A simulated product-agent identity has neither content write nor rule bypass nor release credentials.
  - [ ] The brief identifies app and library owner contracts, reviewer role, coverage and required artifacts. Candidate tests cannot redefine the expected assertions.
- **Verification:** `bun run verify`, `bun run plans:check`, and the synthetic bootstrap/permissions fixture.
- **Progress:** [ ] Not started

### T2 — Prove the protected check and publisher handoff

- **Depends on:** T1
- **Risk:** needs care — untrusted candidate isolation and bypass resistance
- **Likely files:** `docs/conformance.md`, `templates/conformance/`, `tests/`, `specification/README.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Specify the dedicated App identity, immutable per-target policy and isolated candidate execution. Require a live disposable repository rehearsal before activating the protected public path. Keep any credentialed status or publication steps separate from jobs evaluating candidate code, and require trusted handoff validation before production or registry publication.
- **Acceptance criteria:**
  - [ ] A valid fork PR receives the status from the installed App for its tested revision. Changing candidate-local tests, supplying a fake or same-name job, swapping source revision, skipping a check or reusing a stale pass fails to satisfy the gate.
  - [ ] An ordinary contributor cannot alter conformance tests, approved suite pins, status identity, protections or production secrets. A broken guest job produces neither a trusted pass nor a deployed artefact.
  - [ ] The static stage rejects a changed file with hidden Unicode, a workflow with template injection and an unpinned action before any candidate code runs, and each message carries a principle ID where one applies.
  - [ ] Verify a passing exact main SHA and digest, and reject a mismatched credential/policy or digest before a disposable publication. Record evidence without sensitive material.
- **Verification:** `bun run verify`, `bun run plans:check`, and maintainer-reviewed disposable fork and publication fixtures.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, relevant registered commands pass, and evidence is recorded against the exact revision.
- [ ] Specification changes match delivered behaviour. No unintended paths changed.
- [ ] Reuse existing fixtures and add focused cases for the failure modes specified in the tasks. Browser accessibility is owned by the app.
- [ ] The app cut checklist and the first `web-ml` release after activation consume a maintainer-approved immutable suite and a live positive and fail-closed negative run. The actual conformance repository and settings are attested by its human maintainer.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** Actual suite authorship, App installation and privileged workflow configuration belong to the conformance maintainer. The public app release and `web-ml` releases after activation wait for recorded live proof. The first `web-ml` cut does not. The closed apex tester deploy uses its existing CI lane while the new gate is prepared.
- **Non-blocking:** Conformance covers selected invariants; maintainers retain independent review and control of privileged changes.
- **Non-blocking:** Defer a private holdout suite, which helps only against deliberate test gaming, until evidence exists. It is a backlog item, and any later holdout runs after triage in a credential-free sandbox.
- **Non-blocking:** Static checks first reach `samata-ml/web-ml` in phase 1 through the required workflow of the [PR/CI plan](archive/github-pull-requests-and-ci.md). This plan's static stage supersedes that workflow for covered repositories when conformance activates.

## Escalations

None.

## Review fixes

None.
