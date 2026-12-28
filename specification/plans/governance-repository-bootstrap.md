# Governance bootstrap and verified consumer pin

**Status:** ready-for-review | **Updated:** 2026-12-19T22:18:33Z
**Authors:** Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | **Created:** 2026-11-30T10:14:26Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/governance-repository-bootstrap.md](history/governance-repository-bootstrap.md)

## Goal

**Current behaviour:** The sibling governance seed already documents generated principles, its tag-based sync tool and vendored consumer files. There is no independently verified first organisation pin in this checkout.

**Target behaviour:** Governance can publish in phase 2 of the V1 cut from its own reviewed seed. Consumers verify one immutable source revision and byte-identical summary in clean clones.

**Why:** Policy can be reviewed and cited consistently. The maintainer decided on 2026-12-19 that `samata-ml/workflow` and `samata-ml/web-ml` open in phase 1 without it and adopt the pin through ordinary PRs before the app cut.

## Scope

**In scope**

- A governance seed handoff and consumer profile, the immutable summary contract, offline and online parity checks, and adoption guidance.
- Handoff slots for the owner's AI policy and DCO wording, a principle traceability table, a review rubric and the contributor ladder.

**Out of scope**

- Writing or approving policy, publishing governance, editing sibling repositories, and delivering the Dev Container base.
- Writing the AI policy, which the governance owner is developing separately.

**Constraints and invariants**

- Governance bootstraps using a checked-in recipe and its own policy files. It needs neither the hub registry nor a self-pin.
- Policy decisions and RFCs belong to governance. Tooling changes belong to the workflow hub or the adopting repository.
- Every machine-checkable principle names the conformance rule that enforces it in a traceability table, and every judgement principle names its item in a `REVIEW.md` rubric. A principle change is incomplete until that rule or item exists.
- The governance repository requires PRs with the maintainer's code-owner review and signed commits. Two approvals are not possible while there is one maintainer, so a second approval becomes mandatory when a second maintainer joins. This is a recorded deviation.
- Implement in `samata-ml/workflow`, never in the legacy hub. A repository without a lock stays valid until it adopts one.

## Required reading

- V1 release order and [Dev Container migration](archive/dev-container-migration.md) for the independent starter.
- The governance seed's `docs/CONSUMING.md` and `docs/REQUIREMENTS.md`, plus [consumer adoption](../../docs/consumer-adoption.md) and [shared script standards](../../docs/script-standards.md).

## Codebase context

- The governance seed documents `agent/PRINCIPLES.md`, `governance.lock` and `.governance/` in `docs/CONSUMING.md` and `docs/REQUIREMENTS.md`. The original organisation plan specifies the different V1 pin described below.
- The hub has project-specific templates in `templates/` and an existing adoption guide in `docs/consumer-adoption.md`. Verification uses `bun run verify` and `bun run plans:check`.
- **Web guidance and visual reference:** N/A — this plan changes repository tooling or release documentation.
- **Domain skills:** None. Sibling owners select skills for their product changes.

## Technical decisions

| Decision         | Chosen approach and rationale                                                                                                                                                                                                                                                         | Rejected alternative / trade-off                                                                         |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| V1 interface     | Keep the organisation plan's narrow summary pin. Governance supplies a deterministic release projection derived from its accepted policy and documents its relationship to the existing seed sync files.                                                                              | Importing two normative consumer pin formats would leave review and drift checks with competing answers. |
| Approval         | The governance owner approves the summary, release revision and principle IDs. The hub implements the consumer verifier.                                                                                                                                                              | A hub-owned policy copy would put changes outside the governance RFC route.                              |
| Policy structure | The seed's handoff checklist requires stable principle IDs under semantic versions, a traceability table, `REVIEW.md`, `AI_POLICY.md` (owner-authored, including the DCO wording and human accountability) and a contributor ladder in `GOVERNANCE.md`. The hub authors none of them. | A hub-owned copy would bypass the governance RFC route.                                                  |

### Interfaces and behaviour

The V1 release records `dist/summary.md` in the governance root. A spoke's root `governance.lock.json` has exactly `repository` (`samata-ml/governance`), `commit` (full Git SHA), `summaryPath` (`dist/summary.md`) and `sha256` (lowercase hex SHA-256 of raw bytes). Vendor those bytes as `specification/GOVERNANCE.md`. Offline verification checks the lock and local bytes. Online verification compares the source bytes at the fixed repository, commit and path, rejects a floating ref, missing source or redirected/mismatched source, and operates without credentials. The governance root reproducibly validates the generated summary itself. Issues and reviews cite the immutable revision and affected IDs, or a reason none apply. Consumers cite the pinned AI policy from `CONTRIBUTING.md` once a release includes it. Before that the interim paragraph from the community templates stands.

## Specification changes

- [ ] `specification/README.md` explains the policy boundary, summary and pin verification links.

## Implementation tasks

### T1 — Deliver the standalone governance seed handoff

- **Depends on:** None
- **Risk:** routine
- **Likely files:** `templates/governance-*`, `docs/consumer-adoption.md`, `specification/README.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Document the governance owner's licence, policy, policy approval, deterministic summary and release handoff. Provide document-first profile and onboarding templates. Reuse the migration's independent governance container starter through its handoff. Document how the seed derives the release summary from existing accepted policy and verifies generation. Provide the handoff checklist for the traceability table, `REVIEW.md`, the AI policy and DCO wording, and the contributor ladder.
- **Acceptance criteria:**
  - [ ] A seed fixture generates identical bytes on two clean runs with the hub registry unavailable.
  - [ ] The handoff identifies the policy approver, source revision, path, digest and tested local verification command.
  - [ ] The handoff checklist lists the traceability table, the review rubric, the AI policy and the contributor ladder. A seed fixture rejects a traceability row that has neither a conformance rule ID nor a rubric item.
- **Verification:** `bun run verify`, `bun run plans:check`, and the standalone seed fixture.
- **Progress:** [ ] Not started

### T2 — Verify immutable governance pins in consumers

- **Depends on:** T1
- **Risk:** needs care — a locally consistent forgery must fail online
- **Likely files:** `scripts/governance/`, `tests/`, `package.json`, `templates/governance-*`, `docs/consumer-adoption.md`, `specification/README.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Add the reusable verifier, fixture and command documentation. Follow SCRIPT-01–07 where applicable for preflight, inputs, output, role authority, repeatability and tests. Handle online fixture errors without treating a successful local hash check as an upstream verification.
- **Acceptance criteria:**
  - [ ] Valid offline and online fixtures pass. A malformed or floating pin, wrong local digest, missing source, unexpected redirect and differing upstream bytes fail the appropriate check.
  - [ ] Adoption examples show how to add a first pin to an already public repository and replace it through a PR, and cite a policy revision with a principle ID or a justified none.
- **Verification:** `bun run verify`, `bun run plans:check`, and fixed-byte offline/online parity fixtures.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, relevant registered commands pass, and evidence is recorded against the exact revision.
- [ ] Specification changes match delivered behaviour. No unintended paths changed.
- [ ] Reuse existing fixtures and add focused cases for the failure modes specified in the tasks. Browser accessibility is owned by the app.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** The governance owner supplies the first approved revision and release summary. Synthetic fixtures can pass before that publication. Phase-1 cuts do not wait for it; the app cut waits for the real revision.
- **Non-blocking:** The governance owner is developing the AI policy separately. Phase 2 waits for it only through the first approved release.

## Escalations

None.

## Review fixes

None.
