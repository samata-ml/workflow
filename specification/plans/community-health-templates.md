# Shared community files and contribution templates

**Status:** ready-for-review | **Updated:** 2026-12-19T22:18:29Z
**Authors:** Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | **Created:** 2026-11-30T10:14:26Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/community-health-templates.md](history/community-health-templates.md)

## Goal

**Current behaviour:** The hub's old community stub describes shared files, but repository roles and the newer PR evidence contract have yet to be expressed as one reusable set. The app already has a committed licence.

**Target behaviour:** Each public repository can adopt one common set of issue forms, PR fields and contributor guidance while retaining repository-owned licensing, scope and tooling.

**Why:** A contributor can identify the owner and acceptance evidence without relying on private plans.

## Scope

**In scope**

- Reusable issue forms, PR evidence template, contribution and fork guidance, and changelog credit convention.
- Bug and feature issue forms, a PR template with the `PASS`/`FAIL`/`NOT RUN` evidence matrix and an AI-assistance disclosure line, DCO instructions, security reporting guidance, an interim AI paragraph and the defaults for the organisation's `samata-ml/.github` repository.

**Out of scope**

- Authoring governance policy or the full AI policy, deciding sibling licences, standing up required CI checks, importing backlog or publishing repositories.

**Constraints and invariants**

- Use the public policy revision and affected principles or a justified none. Never expose internal paths, private tickets or credentials in examples.
- Retain licence and notice files. Sibling maintainers decide applicable licence and attribution. A DCO is required in every repository (maintainer decision of 2026-12-19). The full AI policy belongs to governance; until it is published, contribution guidance carries one interim paragraph.
- Labels that a form applies must exist in the repository before the form is adopted. [v1-github-intake-and-adoption.md](v1-github-intake-and-adoption.md) defines them.

## Required reading

- [PR evidence contract](github-pull-requests-and-ci.md), [governance bootstrap](governance-repository-bootstrap.md), and [GitHub intake](v1-github-intake-and-adoption.md).
- The hub `LICENSE` or `LICENSE.md`, existing notices and [consumer adoption guide](../../docs/consumer-adoption.md).

## Codebase context

- The existing stub held reusable examples and a contributor-credit convention. Repository-specific verification remains with each caller.
- Use `bun run verify` and `bun run plans:check`. Check generated examples for valid paths and complete evidence fields.
- **Web guidance and visual reference:** N/A — this plan changes repository tooling or release documentation.
- **Domain skills:** None. Sibling owners select skills for their product changes.

## Technical decisions

| Decision              | Chosen approach and rationale                                                                                                                                                                                                                                                                                                                              | Rejected alternative / trade-off                                                                                                        |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Ownership             | Keep forms and convention in the hub, with adoption in each owning repo.                                                                                                                                                                                                                                                                                   | One global form cannot decide the sibling's contribution and licence terms.                                                             |
| Evidence              | Use the same issue and PR fields as the workflow contracts and leave maintainer approvals in the owning PR.                                                                                                                                                                                                                                                | Free-text-only forms risk omitting source and review evidence.                                                                          |
| DCO and AI text       | Require a DCO in every repository. Guidance tells contributors to sign off with `git commit -s`, says a human certifies each commit and agents never add the trailer, asks for substantial AI assistance to be disclosed with the evidence that verified it, and links governance's AI policy once published. Until then it carries one interim paragraph. | Leaving the DCO to each sibling gives inconsistent terms. A commit-trailer disclosure rule is unenforceable.                            |
| Organisation defaults | A public `samata-ml/.github` repository holds only `SECURITY.md`, `CODE_OF_CONDUCT.md` and the profile README. Each repository vendors its issue forms, PR template and `CONTRIBUTING.md`.                                                                                                                                                                 | GitHub ignores every organisation default issue form once a repository has one of its own, and defaults carry no `AGENTS.md` or skills. |
| Intake tracks         | A bug form (steps, expected and actual behaviour, environment) and a feature proposal form (outcome, scope, alternatives). Blank issues are disabled and ideas link to Discussions. A feature needs an `accepted` issue before its PR is reviewed.                                                                                                         | One heavy form for every report drives contributors away, and unsolicited feature PRs waste review time.                                |

### Interfaces and behaviour

Issue forms record repository, outcome, scope, dependencies, acceptance evidence and governing revision/principles. The PR template records owning issue, reviewed base/head, governing revision, plan link and revision when required, checks and an independent review report. Contribution guidance covers setup, conduct, policy and public support/reporting routes. Make fork guidance and contributor attribution explicit where adopted. The PR template ends with the evidence matrix (`PASS`, `FAIL` or `NOT RUN` with a reason), the DCO statement and a line asking for AI assistance to be disclosed with the evidence that verified it. `SECURITY.md` names private vulnerability reporting and the supported versions.

## Specification changes

- [ ] `specification/README.md` links contributor templates once shipped.

## Implementation tasks

### T1 — Create and check shared community templates

- **Depends on:** None
- **Risk:** routine
- **Likely files:** `templates/community/`, `.github/ISSUE_TEMPLATE/`, `.github/PULL_REQUEST_TEMPLATE.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `FORKS.md`, `README.md`, `docs/consumer-adoption.md`, `specification/README.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Create reusable examples and an installation table that identifies ownership for governance, hub, library, datasets and app. Keep the hub's existing licence and notices and use placeholders only for repo-owned public choices. Add the organisation defaults for `samata-ml/.github`, the bug and feature forms, the DCO and interim AI wording, and the security reporting text.
- **Acceptance criteria:**
  - [ ] A new contributor can file a bounded issue and an evidence-complete PR from the templates. Examples cover both affected and no-affected-principle cases.
  - [ ] The bug and feature forms, with blank issues disabled, route an idea to Discussions and a feature to an `accepted` issue first. No form applies a label that the intake plan does not define.
  - [ ] The guidance states the DCO sign-off step, that agents never add a sign-off, and the interim AI paragraph, and refers to no policy that does not yet exist. The organisation defaults contain no repository-specific path.
  - [ ] Examples for each adopter resolve public links and disclose no host paths, private citations or secrets. Fork and credit guidance is explicit.
- **Verification:** `bun run verify`, `bun run plans:check`, and render and inspect example issue and PR forms.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, relevant registered commands pass, and evidence is recorded against the exact revision.
- [ ] Specification changes match delivered behaviour. No unintended paths changed.
- [ ] Reuse existing fixtures and add focused cases for the failure modes specified in the tasks. Browser accessibility is owned by the app.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** Use the interfaces in the governance and PR plans to author examples. Validate exact final template names after those contracts land.
- **Non-blocking:** Governance owns the full AI policy and is developing it separately. Replace the interim paragraph with a link to the pinned policy when it publishes. Check the public `AGENTS.md` templates against the 150-line guidance when adopting them.
- **Non-blocking:** The maintainer creates `samata-ml/.github` as a phase-1 action. Until then the organisation defaults ship only as a template in the hub.

## Escalations

None.

## Review fixes

None.
