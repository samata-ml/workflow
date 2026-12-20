# Shared community files and contribution templates

**Status:** ready-for-review | **Updated:** 2026-12-20T21:27:23Z
**Authors:** Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | **Created:** 2026-11-30T10:14:26Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/community-health-templates.md](history/community-health-templates.md)

## Goal

**Current behaviour:** The hub has a root `CONTRIBUTING.md` that cites Apache-2.0 Section 5 and the workflow guide (L5), but no `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue forms, PR template or `templates/community/`. No check covers community files.

**Target behaviour:** Every public repository can adopt one checked set of issue forms, a PR template, contribution, security and conduct guidance, while keeping its own licence, scope and tooling. The hub adopts the documents and PR template now, and the issue forms once their labels exist.

**Why:** A contributor can find the owner, the intake route and the evidence a PR needs without relying on private plans.

## Scope

**In scope**

- `templates/community/` with the bug and feature issue forms and their `config.yml`, a PR template, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `FORKS.md`, and the `samata-ml/.github` organisation defaults.
- A stdlib checker with tests registered as `community:test` in `bun run verify`.
- The hub's adoption of `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md` and `.github/PULL_REQUEST_TEMPLATE.md`.
- Two `specification/HUMAN.md` items: a rendering rehearsal, and issue-form adoption once labels and Discussions exist.

**Out of scope**

- Governance policy, the full AI policy and the DCO wording, which governance owns. Sibling licences and required CI checks ([github-pull-requests-and-ci.md](github-pull-requests-and-ci.md)). Creating labels, Discussions or the `samata-ml/.github` repository, which are maintainer actions under [v1-github-intake-and-adoption.md](v1-github-intake-and-adoption.md). Fixing `release:scan`.
- The hub's live `.github/ISSUE_TEMPLATE/` in this plan; it is adopted later through the HUMAN.md item.

**Constraints and invariants**

- Never expose internal paths, private tickets or credentials in examples. Keep `LICENSE`, `NOTICE` and `THIRD_PARTY_NOTICES.md` unchanged.
- A DCO is required in every repository (maintainer decision of 2026-12-19). Contributions stay licensed under Apache-2.0 Section 5, and the DCO sign-off additionally certifies the right to submit (maintainer decision of 2026-12-20).
- Code of Conduct: Contributor Covenant 2.1, unchanged except the enforcement contact `bets_article.5p@icloud.com` (maintainer decision of 2026-12-20). Security issues go through GitHub private vulnerability reporting.
- `SECURITY.md` supports the latest tagged release and the default branch only (maintainer decision of 2026-12-20).
- Hub adoption (maintainer decision of 2026-12-20): documents and the PR template now; issue forms only after a `specification/HUMAN.md` item confirms the labels and organisation Discussions exist.
- A form may apply only labels from the intake plan's list (L79). Intake rules follow that plan (L72): no PR is reviewed without an `accepted` issue, and a bug fix also needs a failing regression test in its PR.
- All checker code uses the Python standard library only, and its tests need no network.

## Required reading

- [v1-github-intake-and-adoption.md](v1-github-intake-and-adoption.md) L68–L94 — intake tracks, labels (L79), states (L89) and the maintainer's label and Discussions step (L94).
- [github-pull-requests-and-ci.md](github-pull-requests-and-ci.md) — Technical decisions rows "DCO exemption" and "Required-check list", and the "Merge evidence" grammar under Interfaces.
- [governance-repository-bootstrap.md](governance-repository-bootstrap.md) L57 and L61 — the owner-authored `AI_POLICY.md` with the DCO wording, and the interim paragraph rule.
- `CONTRIBUTING.md` — the current text to preserve and extend.
- `templates/public-release/scan_root.py` — CLI `scan_root.py <root> [--private-path PREFIX]...`; exits 0 on pass, 1 on findings, 2 on a bad root.

## Codebase context

- **Relevant specifications:** The intake plan's labels (L79) are `deferred`, `maintainer-action`, `request`, `plan`, `accepted`, `needs-triage`, `plan:draft`, `plan:ready-for-review`, `plan:ready` and `plan:implemented`. `needs-triage` is the default on a new issue (L89). Ideas go to organisation Discussions (L68, L81). The governance plan has `AI_POLICY.md` carry the DCO wording (L57), and the community interim paragraph stands until a release includes it (L61).
- **Relevant implementation:** `CONTRIBUTING.md` L5 cites Apache-2.0 Section 5; the rest summarises the workflow guide. `README.md` L25–L27 "Contributing and licence" links `CONTRIBUTING.md`. There is no `SECURITY.md`, `CODE_OF_CONDUCT.md`, `FORKS.md`, `.github/ISSUE_TEMPLATE/`, `templates/community/` or CHANGELOG anywhere. `templates/public-release/scan_root.py` detects secrets, home-directory paths, `repo@<hex>` citations, archive links and broken relative Markdown links. `package.json` L22 `release:scan` omits the required root argument.
- **Tests and commands:** `bun run verify`, `bun run plans:check`. `templates/public-release/test_scan_root.py` covers the scanner.
- **Web guidance:** None.
- **Visual reference:** None.
- **Domain skills:** None.
- **Assumptions requiring verification:** None.

## Technical decisions

| Decision           | Chosen approach and rationale                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | Rejected alternative / trade-off                                                                    |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Ownership          | Templates live in `templates/community/` with placeholders of the form `{{UPPER_SNAKE}}`. Each repository vendors and fills them. Adopted files contain no placeholders.                                                                                                                                                                                                                                                                                                                                                 | One global copy cannot carry each sibling's scope and licence.                                       |
| Intake tracks      | `bug.yml` (steps, expected, actual, environment, release or commit) and `feature.yml` (outcome, scope, alternatives) each apply only `needs-triage`. `config.yml` sets `blank_issues_enabled: false`, with a contact link to the organisation Discussions Ideas category. Both forms and `CONTRIBUTING.md` state that no PR is reviewed without an `accepted` issue, and that a bug fix PR also includes a failing regression test.                                                                                             | One heavy form deters reporters; unsolicited PRs waste review.                                      |
| DCO guidance       | Sign off with `git commit -s`. The trailer must read exactly `Signed-off-by: <author name> <<author email>>`, matching the commit author. Agents never add the trailer: a human who used an agent reviews the commits, then signs off with `git rebase --signoff <base>` before opening the PR. PRs opened by a listed maintainer are exempt only for commits authored with a listed maintainer email, as the PR/CI plan defines. The hub links DCO 1.1 (`https://developercertificate.org/`) and states that governance's pinned `AI_POLICY.md` replaces the link once released. | Writing DCO wording in the hub duplicates governance; leaving the agent case open invites agent sign-offs. |
| Contribution terms | `CONTRIBUTING.md` keeps the Apache-2.0 Section 5 sentence and adds: "The DCO sign-off additionally certifies that you have the right to submit the contribution."                                                                                                                                                                                                                                                                                                                                                      | Replacing Section 5 is less precise, because the licence term still applies.                         |
| Interim AI text    | One paragraph: AI assistance is allowed; the human contributor is accountable for every line; disclose substantial assistance in the PR with the evidence that verified it; agents never sign off. It names no policy file that does not yet exist.                                                                                                                                                                                                                                                                          | Waiting for governance leaves contributors without guidance.                                         |
| PR template        | Sections: owning issue (`#<n>`), plan link and verified hash or `none`, the evidence block using the PR/CI plan's keys (`Base:`, `Head:`, `Governance-Pin:`, `Review:`, `Code-Owner-Review:` and one `Check:` row per name in `.github/pr-evidence.json` as `PASS <url>`, `FAIL <url>` or `NOT RUN: <reason>`), a DCO statement and an AI-assistance disclosure line.                                                                                                                                                                   | Free text lets a skipped check read as green.                                                       |
| Security and conduct | `SECURITY.md` names private vulnerability reporting, with a supported-versions table: latest release plus default branch, filled per repository through `{{RELEASE_LINE}}`. `CODE_OF_CONDUCT.md` is the Contributor Covenant 2.1 text with only the contact changed.                                                                                                                                                                                                                                                                | A custom code is less familiar and less tested.                                                    |
| Organisation defaults | `templates/community/org-defaults/` holds `SECURITY.md`, `CODE_OF_CONDUCT.md` and `profile/README.md`, with no repository-specific path.                                                                                                                                                                                                                                                                                                                                                                         | GitHub ignores organisation issue-form defaults once a repository has its own.                      |
| Credit convention  | `CONTRIBUTING.md` states that contributors are credited by GitHub login in the release notes of the release that ships their change. No separate file.                                                                                                                                                                                                                                                                                                                                                                 | A CHANGELOG file does not exist and would duplicate release notes.                                   |
| Verification       | `templates/community/check_community.py` (stdlib) with tests discovered by a new `templates/community/run_community_tests.py`, which copies the release runner (own directory, `test_*.py`, zero tests fails). Registered as `community:test`, inserted before `plans:check` in `verify` and listed in AGENTS.md. Rendering is checked by a maintainer rehearsal recorded in `specification/HUMAN.md`.                                                                                                                                  | Unregistered checks never run.                                                                       |

### Interfaces and behaviour

**`python3 templates/community/check_community.py <root> [--adopted]`** prints one `PASS|FAIL <file>: <rule>` line per check, then `RESULT: PASS|FAIL`. It exits 0 on pass, 1 on any failure and 2 when `<root>` is missing. Without `--adopted`, `<root>` is a template tree laid out like `templates/community/`; with `--adopted`, it is a repository root and only files that are present are checked. Rules:

1. Each `ISSUE_TEMPLATE/*.yml` other than `config.yml` has top-level `name:`, `description:` and `body:` lines. Its `labels:` values are a subset of the intake list above (currently only `needs-triage`). Line-based parsing is used, without PyYAML.
2. `config.yml` contains `blank_issues_enabled: false` and a `contact_links` entry whose URL contains `/discussions`.
3. The PR template contains every evidence key listed under Technical decisions, the strings `Signed-off-by` and `AI assistance`, and `NOT RUN: <reason>`.
4. `CODE_OF_CONDUCT.md` contains `Contributor Covenant`, `version 2.1` and `bets_article.5p@icloud.com`. `SECURITY.md` contains `private vulnerability reporting` and a supported-versions table.
5. `CONTRIBUTING.md` contains `git commit -s`, `git rebase --signoff`, `Section 5`, `developercertificate.org`, `accepted` and `regression test`.
6. Templates may contain only `{{UPPER_SNAKE}}` placeholders. Adopted files contain none.
7. `scan_root.py` is run as a subprocess (60 s timeout); a non-zero exit fails with its findings. Without `--adopted` it scans `<root>`. With `--adopted` it scans a temporary directory holding only the present community files at their repository-relative paths, so unrelated repository content is not scanned. In that mode a relative link to a file outside the community set, such as `LICENSE` or `docs/WORKFLOW.md`, counts as broken only if the target is also missing from `<root>`: the checker copies each link target that exists into the temporary directory before scanning.

Run as `check_community.py templates/community`, and as `check_community.py . --adopted` for the hub's adopted files.

## Specification changes

- [ ] `specification/README.md` links `templates/community/` and the hub's `CONTRIBUTING.md`.
- [ ] `specification/HUMAN.md` holds the items "Community templates rendering rehearsal (community-health-templates)" and "Adopt issue forms after labels and Discussions exist (community-health-templates)".

## Implementation tasks

### T1 — Community templates, checker and hub adoption

- **Depends on:** None
- **Risk:** routine
- **Likely files:** `templates/community/`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `README.md`, `docs/consumer-adoption.md`, `package.json`, `AGENTS.md` — Verification Commands only, `specification/README.md`, `specification/HUMAN.md`
- **Must not touch:** `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md`, `global-skills/`, `templates/github/`, `templates/public-release/`, `.github/workflows/`, `.github/ISSUE_TEMPLATE/`, `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Create every file under `templates/community/` named in Scope and Technical decisions, including the Contributor Covenant 2.1 text with the decided contact. Write `check_community.py`, `run_community_tests.py` and the tests, and register `community:test`. If `package.json` already has `github:test` from the PR/CI plan, keep it; insert `community:test` immediately before `plans:check`. Adopt in the hub, by filling placeholders:
  - root `SECURITY.md` and `CODE_OF_CONDUCT.md`;
  - `.github/PULL_REQUEST_TEMPLATE.md`, using the hub's `.github/pr-evidence.json` check names if that file exists, otherwise the names listed in the PR/CI plan;
  - a revised root `CONTRIBUTING.md` that keeps its current workflow-guide summary and adds intake, DCO, contribution terms, the interim AI paragraph, fork guidance and credit.

  Link `SECURITY.md` and `CODE_OF_CONDUCT.md` from the `README.md` "Contributing and licence" section. Add an adoption table to `docs/consumer-adoption.md`: file, owner (governance, hub, library, datasets, app) and whether it is vendored or an organisation default. Add the two HUMAN.md items:
  - **Rehearsal:** on a disposable organisation repository, copy `templates/community/`, create `needs-triage`, open New issue for each form and one PR. Record one dated row per artefact: artefact, URL, renders as expected (yes or no), maintainer login.
  - **Adoption:** once the intake plan's labels and organisation Discussions exist, an agent copies `templates/community/ISSUE_TEMPLATE/` into `.github/ISSUE_TEMPLATE/` as a `docs:` change, and `check_community.py . --adopted` passes.
- **Acceptance criteria:**
  - [ ] `bun run community:test` discovers `templates/community/test_*.py`, fails when none exist, and `bun run verify` runs it.
  - [ ] `check_community.py templates/community` and `check_community.py . --adopted` pass on the delivered files.
  - [ ] Each rule from 1 to 7 fails a fixture built in a temporary directory that breaks only that rule. Cases include a form applying an undefined label, `blank_issues_enabled: true`, a missing `Check:` row key, a wrong conduct contact, a leftover placeholder in an adopted file, and a home-directory path caught by `scan_root.py`.
  - [ ] The adopted `CONTRIBUTING.md` keeps the Apache-2.0 Section 5 sentence and states the DCO certification, exact trailer matching, the agent rule, the maintainer exemption, the `accepted`-issue and regression-test rules, and the interim AI paragraph. It names no policy file that does not exist.
  - [ ] `LICENSE`, `NOTICE` and `THIRD_PARTY_NOTICES.md` are unchanged, and the existing `skills:test`, `release:test` and `plans:check` results are unchanged.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, and `bun run verify` and `bun run plans:check` pass.
- [ ] Every item under _Specification changes_ is ticked. No unintended paths changed.
- [ ] Before closure, the rehearsal item in `specification/HUMAN.md` has a "renders as expected: yes" row for each form, the config and the PR template; any "no" becomes a review fix. The adoption item may stay open.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** The intake and governance plans are still `ready-for-review`. This plan uses their current text (labels at L79, intake rules at L72, interim paragraph at L61). If either changes those, the follow-up belongs to that plan's review, and the checker's label list is updated by a review fix here.
- **Non-blocking:** `release:scan` in `package.json` L22 omits the required root argument. This plan calls `scan_root.py` directly and does not fix the script. Owner: a separate `fix:` change.
- **Non-blocking:** The PR/CI plan's T1 also edits `package.json` `verify`. Whichever lands second rebases, and both runners stay in the chain.
- **Non-blocking:** The conduct contact `bets_article.5p@icloud.com` is published in every adopting repository by the maintainer's decision. Changing it later means a template change plus re-adoption.

## Escalations

None.

## Review fixes

None.
