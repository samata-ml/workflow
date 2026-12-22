---
name: finalise-plan
description: Use only when the user explicitly asks to finalise a named existing plan under specification/plans/. Coordinates bounded fresh author and reviewer sessions until the plan is independently verified ready or the loop reports why it stopped. Never implements.
model: sonnet
effort: medium
---

# Finalise Plan

The coordinator never invokes maintainer-only `plans:review amend`. An approved plan's wording correction needs the explicit maintainer handoff in `docs/WORKFLOW.md`; a design or scope change returns to planning and independent review.

> **Routing Profile:** The coordinator is a mechanical loop on `Claude Sonnet 5.5` (Medium). Each delegate follows its own skill's routing (`create-plan`, `verify-plan`).

Coordinate fresh `create-plan` (author) and `verify-plan` (reviewer) sessions for one existing plan. The coordinator reads state and schedules phases. The role skills own every plan edit, gate mutation, commit and landing. The coordinator writes no file, changes no Git state and records no gate decision.

## Invocation

`/finalise-plan [<plan-path>] [--max-cycles <N>]`

- `N` is a positive base-10 integer, default `5`. Reject malformed, missing, duplicate or extra arguments before delegating. An answer to a recorded question is an extra argument: there is no answer channel.
- Resolve the path to one tracked regular Markdown plan directly under `specification/plans/`, or a tracked plan under `specification/plans/archive/` for terminal reporting. Reject the index, `specification/plans/BACKLOG.md`, directories, symlinks and paths outside the repository. When the path is omitted, use the user's references only if they identify exactly one existing plan; otherwise ask for the path. An active plan needs its committed entry in `specification/plans/README.md`.
- Entry and boundary dirty check. At entry and at every phase boundary run the dirty-path command on the coordinator's own repository root and, when `git:status` reports a holder worktree for the target, on that holder. If either lists the selected plan or `specification/plans/README.md`, report the paths and worktree, ask the user to land or discard those edits themselves, and stop without delegating. Re-invocation starts afresh. Leave unrelated local work alone. Unlanded work on other session branches is not inspected: step 4 stops the loop once it lands.

Initial status and action:

- `draft`: if the Blocking field is `None`, start a fresh author phase. Otherwise report the recorded questions verbatim, give the standalone `/create-plan <plan-path>` hand-off and stop with zero cycles, without delegating.
- `ready-for-review`: start a fresh review phase after the plain gate check.
- `ready`: run `plans:review check <plan-path> --rev <tip> --require-ready`. If valid, report success with zero cycles. If invalid, report the gate failure and hand off for independent correction or review.
- `stub`: report the status and hand off to `create-plan` in a fresh session to expand it.
- `implemented` or `archived`: report the terminal state without delegating or changing the plan.
- Missing, malformed or unknown status: report the invalid input and stop. The canonical submission spelling is `ready-for-review`.

## Coordinator commands

Run each from the repository root as one standalone operation, with no chains, pipelines, subshells or redirections, and with revision arguments as plain object names or ranges (no `^`, `~` or brace suffixes). Each is read-only. Run nothing else apart from host delegation.

- Target tip: `git rev-parse --verify refs/heads/<target>`
- Plan blob and regular-file mode: `git ls-tree <rev> -- <plan-path>` (mode `100644` required)
- Plan text and index row: `git show <rev>:<plan-path>`, `git show <rev>:specification/plans/README.md`
- Plan check and fingerprint: `bun run plans:review check <plan-path> --rev <rev> [--require-ready]`, `bun run plans:review fingerprint <plan-path> --rev <rev>`
- Commits touching the plan during a phase: `git log --format=%H <starting tip>..<new tip> -- <plan-path>`
- Parent plan blob of the landed commit: `git log -1 --format=%P <commit>` (exactly one parent), then `git ls-tree <parent> -- <plan-path>`
- Coordinator repository root: `git rev-parse --show-toplevel`
- Target holder worktree: `bun run git:status`
- Dirty plan/index paths: `git -C <path> --no-optional-locks status --porcelain -- <plan-path> specification/plans/README.md`, where `<path>` is the coordinator root or the target holder (holder run skipped when the target is not checked out)

For step 4, run `bun run plans:review check-handoff <plan> --role <author|reviewer> --target <branch> --start <commit> --expected-blob <blob> --landed <commit>`. The command validates the Git receipt and the outcome rules in steps 4–6, then returns the committed evidence and outcome as JSON. Use the same host checks and stop rules for missing receipts, permission denials and pending decisions.

## Sequential phases and durable hand-off

1. **Snapshot.** Resolve the shared target: `plan/<slug>` when it exists, otherwise `main` in the private lane. In the pull-request lane (`.github/pr-evidence.json` on `main`) it is always `plan/<slug>`, created first with `bun run git:sync plan/<slug> --create` if missing, so resolution never changes during the loop. Record its tip, the plan blob and the matching index row. Validate the committed plan with `plans:review check <plan-path> --rev <tip>` for draft or submitted status and record `plans:review fingerprint <plan-path> --rev <tip>`. Repeat these reads at each phase boundary. Full `plans:check` runs in the delegate's checkout, not here.
2. **Capability check.** Before launching, establish that the host can supply independent contexts, writable isolated worktrees (each with its own session branch per root `AGENTS.md`), both role skills, their required Scout access and a completion signal. Use fresh native sessions without prior conversation history. Find the role skills through the host first, then through project or installed skill paths available to the session. If any capability is missing, finish with the exact phase and plan path for a fresh manual session. A read-only result and an already-valid `ready` need no delegate.
3. **Hand-off.** Supply the role (`author` or `reviewer`), the role skill, the canonical plan path, the shared target, the starting commit, the expected plan blob and `finalise-plan` as coordinator, and nothing else. The reviewer receives no author transcript or prior recommendation; its evidence comes from the repository and the durable plan history. The role syncs its own worktree, checks the blob and target, lands exactly one commit and returns a receipt naming the role, session identity, starting blob, landed commit if any and any blocking result. No delegate receives user answers.
4. **Verify the phase.** Wait for actual completion. On a failure, denial, pending user decision or unresolved `BLOCKED` (one not cleared by a followed `REMEDY: agent:` line), stop and report the landed state observed and the delegate's reason. For a completed phase, re-read the target and check the receipt against Git: exactly one commit in `<starting tip>..<new tip>` may touch the plan, and it must be the receipt's landed commit. Its single parent must hold the expected starting blob, and the landed blob and index row must match the target tip. Stop if no commit or several commits touched the plan, the plan or index paths are dirty in the target worktree, or the target resolution changed (for example a `plan/<slug>` branch appeared). Unrelated target commits may advance the tip. Never approve from an unlanded commit or stale checkout.
5. **After authoring.** Expect `ready-for-review`, no open blocking question and valid gate metadata. The selected index row's Status cell, read with `git show <rev>:specification/plans/README.md`, must equal `ready-for-review`; otherwise stop with a diagnostic. A landed `draft` with a non-`None` Blocking field ends the invocation: report the questions verbatim with the standalone `/create-plan <plan-path>` hand-off. Any other unchanged or unexpected result ends it with a diagnostic.
6. **After review.** Compare review-history rows from `git show` of the starting and landed revisions (from `history/<slug>.md` when the plan has a `**History:**` pointer): prior rows must remain in order and exactly one new row (four columns, escaped pipes respected) be appended. A rejection requires `draft`, a valid plain `--rev` check and a `changes-requested` row with actual reviewer, UTC time and actionable findings. Approval requires exact `ready`, a new `approved` row agreeing with the verifier header, and a passing `--require-ready` check. The verified fingerprint must equal the pre-review fingerprint, and a rejection must leave the same normative fingerprint. The selected index row's Status cell, read with `git show <rev>:specification/plans/README.md` at the landed revision, must equal the landed plan status (`draft` after a rejection, `ready` after an approval); otherwise stop with a diagnostic. Validate stored state even when the delegate reports success. A `ready` entry may carry a valid legacy migration record the gate accepts.
7. **Cycles.** Count one cycle for each newly recorded review decision, including a review-only first cycle for an initially submitted plan. A valid approval ends the loop. A valid rejection with budget left returns to the author. After the last allowed rejection stop on the landed `draft` with its latest findings, before starting another author. An author blocked before a review completes consumes no cycle.

## Reporting

Include the plan path, observed status, completed cycles and the latest relevant findings or the stop reason. On approval include the reviewer, UTC time, verified fingerprint and landed commit. If the target cannot be read, label the last verified snapshot as such. State that the workflow stopped before implementation. Give the exact manual phase invocation only when a human hand-off is needed: `/create-plan <plan-path>` for an author phase or `/verify-plan <plan-path>` for a review phase, each in a fresh session, then `/finalise-plan <plan-path>` to resume. State that an unresolved `BLOCKED` landing stops the loop. Lay the report out as the [reporting contract](../implement/references/reporting.md) sections: cycles, findings and the stop reason under Done, manual phase invocations under Needs your action or Next.

## Permissions

Commands it may request: `plans:review check` and `fingerprint` with `--rev`, `plans:review check-handoff`, `git:status`, and the read-only `git rev-parse --show-toplevel`, `git rev-parse --verify`, `git ls-tree`, `git show <rev>:<path>`, `git log --format=…` and `git -C <path> --no-optional-locks status --porcelain` forms in §Coordinator commands. Write boundary: none; the coordinator edits nothing. This skill's frontmatter grants no tools; project settings and higher-priority rules decide access, and no grant widens this phase's authority.

## Reference scenarios

Use a disposable repository with a submitted plan, a deliberate review finding and no real user data.

- **Reject then approve:** review (rejection, cycle 1) lands, a fresh author revises and resubmits, a fresh review approves (cycle 2). The reviewer context receives neither the author's transcript nor a prior recommendation.
- **Stops:** valid `ready` reports zero cycles; invalid approval, wrong path, unsupported status, dirty selected plan or index at entry or a boundary, failed landing, competing landed plan or index change, zero or several plan commits, an index row Status that differs from the landed plan status (for example `ready` landed while the row says `ready-for-review`), unsupported isolation and missing or stale decision records each stop with a diagnostic.
- **Human question:** a draft with a non-`None` Blocking field stops with the questions and the standalone hand-off; a later `/finalise-plan` starts at review.
- **Cap:** `--max-cycles 1` stops at the first valid rejection and starts no author.
