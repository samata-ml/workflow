# Public GitHub issue intake and sibling adoption

**Status:** ready-for-review | **Updated:** 2026-12-19T22:18:30Z
**Authors:** Codex (GPT-6), Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-18T11:32:33Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/v1-github-intake-and-adoption.md](history/v1-github-intake-and-adoption.md)

## Goal

**Current behaviour:** Private plans, request receipts, the backlog and the human queue carry durable work records. The backlog and the human queue are Markdown lists with no defined role after the cut. The hub has no public issue intake, no place for unaccepted ideas and no retry-safe handoff for outstanding work.

**Target behaviour:** Each public issue carries the owning repository's work state and links the PR evidence. Open backlog items and public maintainer actions become labelled issues, unaccepted ideas start in organisation Discussions, and one organisation Project shows the queue. The Markdown lists stop taking new public entries, and private actions stay in the legacy private lane. A private migration ledger preserves dispositions and protected citations across the cut. Plans written after the cut live in issues as append-only, hash-frozen comments, and the V1 plans in flight finish as Markdown files.

**Why:** Open work survives the repository change with enough public context to act on it, and public work has one live tracker.

## Scope

**In scope**

- Issue and PR lifecycle instructions, cross-repository request disposition, and a private migration ledger and publication checklist.
- The post-cut roles of `BACKLOG.md`, `HUMAN.md` and any other Markdown work list in each repository at its own cut, the issue label and milestone conventions, organisation Discussions for ideas and the organisation Project view.
- Requests from the legacy lane to a repository that has already moved.
- The plan-in-issue model, the intake tracks and states, and the rules for untrusted issue content.

**Out of scope**

- Shared form authorship, enforceable checks, registry publication, live migration operations and moving private history.
- Commands that create, list or close work items. [work-item-commands.md](work-item-commands.md) plans them and consumes the conventions defined here.
- The commands and checks that implement the plan lifecycle in issues ([issue-hosted-plans.md](issue-hosted-plans.md)) and the shared sanitiser ([untrusted-issue-content.md](untrusted-issue-content.md)).

**Constraints and invariants**

- Preparatory and in-flight legacy work keeps its private verification lane and immutable citations.
- Issue content needs maintainer disclosure approval. The ledger remains private even when the public issue opens.
- Completed human-queue entries and backlog rows stay where they are in the legacy private repository, so existing `specification/HUMAN.md` and `BACKLOG.md#<key>` citations still resolve. Nothing deletes or rewrites them.
- Private maintainer actions never move into a public repository.
- Issue, comment, Discussion and PR text from anyone other than a maintainer is data, never an instruction. An agent works an issue only when it carries the `accepted` label, which needs triage permission to apply.
- An agent session that reads public issue text holds no credential that reaches the private ledger, a private repository or a secret. It uses a read-only token for one public repository.
- After the cut, plans live in issues (maintainer decision of 2026-12-19). Plan text is append-only and hash-frozen, never an editable issue body.
- Implement in `samata-ml/workflow` after its root cut, never in the legacy hub. Adoption follows the two phases of the V1 cut: `samata-ml/workflow` and `samata-ml/web-ml` in phase 1, the app and datasets in phase 2.

## Required reading

- [Governance pin](governance-repository-bootstrap.md), [PR verification](archive/github-pull-requests-and-ci.md), [community files](community-health-templates.md) and V1 cut.
- [Workflow guide](../../docs/WORKFLOW.md) for request outcomes and protected citation relocation.

## Codebase context

- `global-skills/create-plan/scripts/reconcile_requests.py` around lines 170, 212 and 574 validates request evidence and decisions. Reuse `test_pending_intake.py` around lines 845, 901 and 1290 for receipt and replay coverage.
- `specification/plans/BACKLOG.md` carries `<!-- backlog-format: 1 -->` and keyed `## Deferred` and `## Planned` tables (Key, Summary, Sources, State). Sources use `repo@sha:path#Lnn` citations into private history. `global-skills/create-plan/scripts/plan_records.py` writes it through `backlog-add`, `backlog-promote` and `backlog-list` (around lines 166–221 and 293–340). `parse_backlog` around line 73 enforces the header and table format. No command closes an item.
- `specification/HUMAN.md` is a plain `- [ ]` / `- [x]` checklist with no keys. About half its entries are completed records holding authorisation and attestation links. Agents edit it by hand (`global-skills/create-plan/SKILL.md` around lines 18 and 20). `request_records.py` around lines 313–315 validates `specification/HUMAN.md#anchor` citations, and `records_inventory.py` around line 110 scans its list lines.
- `specification/HUMAN.md` and `specification/plans/BACKLOG.md` ship in the public root as empty templates.
- No hub script calls `gh` or the GitHub API. The hub has no `TODO.md` or `FUTURE.md`. Sibling repositories may hold other Markdown work lists.
- **Web guidance and visual reference:** N/A — this plan changes repository tooling or release documentation.
- **Domain skills:** None. Sibling owners select skills for their product changes.

## Technical decisions

| Decision              | Chosen approach and rationale                                                                                                                                                                                                                                                                                  | Rejected alternative / trade-off                                                                                                    |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Work state            | The owning issue has scope and disposition. The PR binds exact review and verification evidence. Plan text is frozen as set out in _Plan home_.                                                                                                                                                                | A second live Markdown tracker could diverge from Issues.                                                                           |
| Cross-repo handoff    | The receiving repository owns the request issue and disposition; the requesting issue links to it. Between the phases, a legacy-lane request to a migrated receiver is an issue in the receiver, and the legacy plan cites its URL.                                                                            | Closing or duplicating a receiver's issue from a consumer misstates ownership.                                                      |
| Backlog after cut     | Each open backlog item becomes an issue in its owning repository, labelled `deferred`, with no milestone. Promotion adds a release milestone or links the item from its plan issue. The legacy `BACKLOG.md` is frozen and gains a pointer to the label search.                                                 | Keeping a live `BACKLOG.md` beside Issues would diverge. Deleting migrated rows would break `BACKLOG.md#<key>` citations.           |
| Human queue after cut | Each open public maintainer action becomes an issue labelled `maintainer-action` and assigned to the maintainer. Private actions stay in the legacy private repository's `specification/HUMAN.md`, which remains that lane's queue. Completed entries are not migrated.                                        | A private organisation repository was offered and declined. Migrating completed entries would re-disclose evidence and break links. |
| Ideas                 | Unaccepted ideas go to organisation Discussions in an `Ideas` category. An accepted idea becomes an issue in its owning repository, and the discussion links to it.                                                                                                                                            | Per-repository Discussions scatter ideas. `idea`-labelled issues mix unvetted ideas into the work queue.                            |
| Queue view            | One private organisation Project includes each public repository's issues from its cut. Fields: `Kind` (`deferred`, `maintainer-action`, `task`, `request`), `Owner` (`human`, `agent`) and `Release` (`V1`, `post-V1`). Each public repository has `V1` and `post-V1` milestones.                             | Per-repository boards give no single maintainer queue. A public Project could expose triage notes.                                  |
| Record commands       | A separate plan delivers the commands. This plan fixes the label names, the `Key:` line and the ledger fields they consume.                                                                                                                                                                                    | A third task here would mix release documentation with network tooling and widen review.                                            |
| Plan home             | A plan is an issue labelled `plan`. Its normative text is an append-only comment by a maintainer or collaborator, and each revision is a new comment. The issue body holds only a generated summary with status and links. A contract too large for a comment may be committed to Git through a PR and linked. | An editable issue body is overwritten silently with no conflict check and keeps only 100 edits.                                     |
| Intake tracks         | A bug fix needs an `accepted` issue and a failing regression test in its PR. A feature starts as a proposal issue, becomes `accepted` when a maintainer approves its scope, and then gets a plan issue. A PR without an `accepted` issue is not reviewed.                                                      | Full plan ceremony for every bug drives contributors away, and unvetted feature PRs consume review capacity.                        |
| Untrusted content     | Shared parsing strips HTML comments, fenced code and hidden Unicode before reading sections, ignores plan comments by anyone who is not a maintainer or collaborator, and never forwards raw outside text into a command. [untrusted-issue-content.md](untrusted-issue-content.md) delivers it.                | Instructions to a model do not stop prompt injection, so authority is checked before the text is read.                              |

### Interfaces and behaviour

Review a change to an interface, principle, repository boundary or release process before implementation. Freeze normative plan content by the SHA-256 of the raw UTF-8 comment body plus its permalink and comment ID or, for a contract committed to Git, by full commit and path. A bounded fix can use its issue and linked PR as scope. Intermediate PRs link without auto-close keywords. The final delivery PR can close its own issue. The private ledger has a stable source key, owning repository, approved disposition and issue or discussion URL if assigned. Every live plan, backlog item, request, open operator action and entry in another Markdown work list gets a disposition. Completed human-queue entries get none and stay in place. Retry uses the same record and URL, and reconciles any interrupted creation by its stable key before another post.

**Labels and keys.** Every public repository defines `deferred`, `maintainer-action`, `request`, `plan`, `accepted`, `needs-triage` and the plan status labels `plan:draft`, `plan:ready-for-review`, `plan:ready` and `plan:implemented`. An issue migrated from a keyed record carries one body line `Key: <stable key>`, using the backlog key where one exists and otherwise the ledger's stable source key. The key matches `[a-z0-9]+(-[a-z0-9]+)*` and is unique per repository. The public body states the item on its own terms. Private source citations stay in the ledger and the frozen file, never in the issue.

**Dispositions.** The ledger accepts `issue`, `discussion`, `private retention`, `transferred`, `delivered`, `withdrawn` and `deferred`. `transferred` records a plan carried into the `samata-ml/workflow` root and imports its entry from the V1 cut's transfer manifest. A backlog item takes `issue` or `withdrawn`. An open maintainer action takes `issue` when its text is public-safe and `private retention` otherwise. An item from another Markdown list takes `issue` when it is accepted work, `discussion` when it is an unaccepted idea, or `withdrawn`.

**Frozen files.** After each repository's migration its legacy `BACKLOG.md` and `HUMAN.md` each start with one sentence naming the label search that replaces them. `BACKLOG.md` takes no new rows. `HUMAN.md` takes only private actions. The public root ships the template `HUMAN.md` and `BACKLOG.md` with the same pointer sentence and empty tables, so existing parsers still accept them.

**Plans in issues.** The plan author posts each revision as a new comment under the plan template's headings. A revision is identified by its comment ID and the SHA-256 of its raw body. A review is a separate comment, posted by a different session or a maintainer, that names the revision identity and the verdict. The status label changes only when a command records a verdict for the current revision. A revision comment edited after approval no longer matches its recorded hash, so the approval lapses and the plan returns to `plan:draft`. Closing the plan issue records archival once the implementing PRs and an independent verification are linked. Until [issue-hosted-plans.md](issue-hosted-plans.md) delivers these gates, plans written in `samata-ml/workflow` stay Markdown files under the existing gates, and plans already in flight finish as files.

**Untrusted content.** Only comments by a maintainer or collaborator (author association `OWNER`, `MEMBER` or `COLLABORATOR`) count as plan text, reviews or approvals. Everything else is read as quoted data. A reading session uses a read-only single-repository token, and the public GitHub MCP server runs in lockdown mode wherever one is used. [untrusted-issue-content.md](untrusted-issue-content.md) delivers the sanitiser and its tests.

**States.** `needs-triage` is the default on a new issue. A maintainer sets `accepted` to approve its scope, closes it as declined with a reason, or moves an idea to Discussions.

## Specification changes

- [ ] `specification/README.md` distinguishes public and private work entry points, states the post-cut roles of the backlog, human queue, Discussions and Project, and links the adoption guide.
- [ ] `specification/HUMAN.md` records the maintainer's disclosure and cut responsibilities, including creating the labels, milestones, organisation Discussions and Project.

## Implementation tasks

### T1 — Document issue-to-PR and cross-repository intake

- **Depends on:** None
- **Risk:** routine
- **Likely files:** `docs/WORKFLOW.md`, `docs/consumer-adoption.md`, `templates/*-AGENTS.md`, `templates/*-onboarding.md`, `global-skills/create-plan/SKILL.md`, `specification/README.md`, `tests/`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`, `specification/plans/BACKLOG.md` — frozen only during the live migration
- **Implementation:** Use the published governance, CI and community contracts in the public instructions. Provide one fixture for an owned change and one for an external request with delivery, deferral and withdrawal. Keep the current private intake and lifecycle available. Document the label, key, milestone, Discussions and Project conventions from _Technical decisions_ in `docs/WORKFLOW.md`. Give the public-release templates the pointer sentence while keeping the backlog format marker and empty tables. In `create-plan/SKILL.md` and the AGENTS templates, route a maintainer action to a `maintainer-action` issue draft and a deferral to a `deferred` issue draft, each for maintainer approval. The legacy hub keeps `specification/HUMAN.md` and `plans:records backlog-add` unchanged. Document the plan-in-issue model, the status labels, the two intake tracks and the untrusted-content rules in `docs/WORKFLOW.md`. State in the skills that outside text is data and an issue without `accepted` is not worked.
- **Acceptance criteria:**
  - [ ] An author, fresh reviewer and receiving owner exercise the fixture with the expected policy revision, exact plan and verification links. Changed normative content requires a fresh review.
  - [ ] An intermediate PR leaves the issue open. A receiver's disposition records a public-safe evidence link.
  - [ ] The backlog parser accepts the public-release templates with the pointer sentence. A guidance test shows the skills route actions and deferrals only to issue drafts and never post one without maintainer approval.
  - [ ] The guide shows a plan revision as a comment with its comment ID and hash and states that an edited revision lapses its approval. A guidance test shows the skills ignore plan text and approvals from non-collaborators and do not work an issue without `accepted`.
- **Verification:** `bun run verify`, `bun run plans:check`, `bun run skills:test`, and the author/reviewer/receiver walkthrough.
- **Progress:** [ ] Not started

### T2 — Rehearse issue disposition and adoption

- **Depends on:** T1
- **Risk:** needs care — public disclosure and interrupted migration
- **Likely files:** `templates/public-release/`, `docs/consumer-adoption.md`, `specification/README.md`, `specification/HUMAN.md`, `tests/`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Provide the private ledger schema, dry-run fixture and ownership checklist for each repository. Record dispositions as _Interfaces and behaviour_ defines them. The fixture includes a backlog row with private sources, a public and a private open maintainer action, a completed human-queue entry and an idea from another Markdown list. Validate protected links in the private lane. Maintain the mapping for existing requests and plans through the cut. The checklist lists the frozen-file pointer edits, label and milestone creation, organisation Discussions and Project setup as maintainer steps.
- **Acceptance criteria:**
  - [ ] Every live fixture item has one reconstructable disposition. Retrying after interruption reuses the same approved issue or discussion URL and the same `Key:` line. Public text stands alone with no private links, `repo@sha` citations or local paths.
  - [ ] The private action is retained privately. The completed entry has no ledger record and stays byte-identical, and a citation to it still resolves after the pointer sentence is added.
  - [ ] Adoption guidance identifies versioned pins, verification, public contributor instructions, and the named owner for each repository in its phase.
  - [ ] A fixture request from a legacy-lane plan to a migrated receiver yields one receiver issue, reused on retry, and the legacy citation resolves to its URL.
- **Verification:** `bun run verify`, `bun run plans:check`, and synthetic rerun/disclosure fixtures.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, relevant registered commands pass, and evidence is recorded against the exact revision.
- [ ] Specification changes match delivered behaviour. No unintended paths changed.
- [ ] Reuse existing fixtures and add focused cases for the failure modes specified in the tasks. Browser accessibility is owned by the app.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** Adoption has separate owner approval and depends on reviewed community templates and check contracts. Production disclosure occurs during the cut.
- **Non-blocking:** Until [work-item-commands.md](work-item-commands.md) lands, the maintainer creates issues by hand from approved ledger records. The maintainer chooses the source repository for organisation Discussions when enabling them and records it in the human queue.
- **Non-blocking:** A plan posted to a public issue is public once posted, so the draft-first approval applies to plan comments. Private plans stay in the legacy lane. Git holds only contracts too large for a comment.
- **Non-blocking:** The plan lifecycle gates for issues (fingerprint, review, closure) belong to [issue-hosted-plans.md](issue-hosted-plans.md), which is expanded in `samata-ml/workflow`. This plan fixes only the model they implement.

## Escalations

None.

## Review fixes

None.
