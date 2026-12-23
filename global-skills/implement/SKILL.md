---
name: implement
description: Execute approved plans task by task, verify and commit each, then start independent implementation review. Runs in a forked context and obeys repository commands and domain skills.
model: sonnet
effort: medium
context: fork
---

# Implement

> **Routing Profile:** `Claude Sonnet 5.5` (Medium) · `Gemini 4 Hydrogen` (High) · `GPT-6.1 Terra` (High). Runs in a **forked context window** so intermediate edits and test logs do not pollute the main session.

Execute the **approved plan** strictly without unrequested refactoring. Inspect only the selected task, its `## Required reading`, relevant code, and tests.

**Goal: finish the plan.** Unless the user names a single task, keep going until every open `Rn` and `Tn` item is complete and the plan is `implemented`, then start `/verify-implementation` (see the final section). Do not pause between tasks to ask whether to continue. Stop early only for a genuine blocker (see "Stop and escalate"), landing every completed task first so a rerun resumes at the next unchecked item.

## Non-negotiable rules

- **Approved plans only:** A `ready` plan needs a valid independent stamp and matching fingerprint; `implemented` permits only eligible review fixes. Never self-approve or implement `stub`, `draft`, `ready-for-review` or `archived` plans.
- **No unrequested refactoring:** Follow the plan's architecture, interfaces, dependencies, scope, acceptance criteria, invariants, accessibility, and privacy/security constraints. Never silently add dependencies, change public contracts, redesign components, weaken tests, or expand scope.
- **Shell restriction (`Verification Commands` only):** Restrict Bash/terminal command execution strictly to the **`Verification Commands`** and plan-gate commands defined in the target repository's root `AGENTS.md`, plus the bundled gate scripts below and the read-only checks allowed by [denial recovery](references/denial-recovery.md). Do not invent ad-hoc scripts, alternate package managers, or unapproved binaries.
- **Obey repository rules:** Follow root `AGENTS.md`; it is usually in context already, so open it only if it is not, and open `CLAUDE.md` or `GEMINI.md` only if it is a regular file with its own rules. If the plan or `AGENTS.md` designates domain skills (e.g., `lit-component-implementer`), read and follow them for the affected tasks.
- **Truthful reporting:** Report exact commands run and real PASS/FAIL counts. Never modify tests or snapshots to conceal failures.

## Execute a task

1. **Select plan.** Use the specified `specification/plans/<name>.md`. Exclude the index and `BACKLOG.md`. If omitted, proceed only when exactly one `ready` plan is unambiguous; otherwise ask.
2. **Select task.** Run the loop below for each eligible item in order: open `Rn` items first, then the first unchecked `Tn` whose dependencies are met, until none remain. If the user names a single `Tn` or `Rn`, do only that one.
3. **Preflight branch, provenance & task gate.** All work targets `plan/<slug>`, but never check it out in your session worktree (root `AGENTS.md` Git workflow). Run `bun run git:sync plan/<slug> --create` before the first task: it creates `plan/<slug>` from `main` if missing (it already exists in the pull-request lane) and gives a detached worktree its own session branch. Before **any code changes**, run from repository root:
   ```sh
   bun run plans:review check specification/plans/<name>.md --require-ready
   ```
   - **Resolve environment blockers first.** After `git:sync` and `plans:review check --require-ready`, and before `plans:task`, resolve any open environment item in `## Escalations` as [escalation-format.md](references/escalation-format.md) specifies. Do this once per session, not before each loop item.
   - **Select the item.** Use `bun run plans:task specification/plans/<name>.md`, adding `--task <ID>` to select explicitly. If either gate fails, **stop** and escalate or request re-verification, unless its output ends with `REMEDY: agent:`, which you follow once ([§ Wrapper remedies](references/reporting.md#wrapper-remedies)).
   - **Environment check.** After `plans:task` selects the item, if the target `AGENTS.md` Verification Commands has an `**Environment check:**` entry and resolution has not already rerun it successfully this session, run it once per session before any code change. Apply [denial recovery](references/denial-recovery.md) to a failure; escalate a confirmed gap against the selected item.
4. **Orient narrowly.** Run `bun run plans:task specification/plans/<name>.md --brief <ID>`: it prints the selected item and orientation without history; [compact briefs](../../docs/WORKFLOW.md#compact-task-brief-requirements) retain applicable requirements. Inspect only the task's likely files and tests.
5. **Implement minimally.** Change only the files required for the task (never edit `Must not touch` files). Apply existing patterns, TSDoc, and accessibility conventions.
6. **Verify against `AGENTS.md` `Verification Commands`.** Check every approved acceptance criterion. Use [Proportionate testing](../create-plan/references/decision-checklist.md#proportionate-testing) when choosing which tests to add or update. Escalate a material question about coverage using the process below. Run the task's `Verification` entries and the repository `Verification Commands` from `AGENTS.md` (excluding any `**Environment check:**` entry, which runs only in step 3). Where verification records are adopted, do not run `bun run verify` here: the step 7 `--verify` run is that full run, so run only the task's other entries. When a verification command fails with a recognised denial or a missing-tool claim, follow [denial recovery](references/denial-recovery.md) before counting a substantive attempt; a sandbox replay is not one. Run `bun run plans:baseline` only when the target repository's `AGENTS.md` `verify` path registers that consumer wrapper; keep root workflow verification on Python (`bun run verify`). If an in-scope fix fails verification, repair and rerun; after two substantive failed attempts, stop and escalate rather than looping.
7. **Check scope, complete atomically & commit.** Before staging, run the scope and hygiene gate from repository root (`<ID>` is `Tn` or `Rn`):
   ```sh
   bun run plans:task specification/plans/<name>.md --check-scope --task <ID>
   ```
   Resolve any `BLOCKED:` scope or TypeScript hygiene findings (or escalate) before staging, and review any `WARNING:` paths outside `Likely files`.
   In a repository that has adopted verification records, run `bun run plans:task <plan> --verify <ID>` after the last file edit. It runs the registered `bun run verify` once, prints `VERIFIED: <ID>` and the last 3 lines on success, or the last 120 lines and the full-log path (`.agent-workflow/verification/<key>/<run>/verify.log`) on failure. Add `--use-verification` to completion and keep manual acceptance observations and other checks in `--evidence`. Rerun verification if an input changes before completion.
   For opted-in checks, follow the [manual evidence obligations](../../docs/WORKFLOW.md#named-verification-and-manual-observations) before completion.
   After verification passes, record task or review-fix completion atomically:
   ```sh
   bun run plans:task specification/plans/<name>.md --complete <ID> --agent '<Agent>' --model '<actual model>' --evidence '<commands run, real pass/fail results, changed paths>'
   ```
   `--complete` re-checks eligibility and scope, ticks only that item's acceptance criteria and `Progress` (or `Rn` checkbox), refreshes `Updated`, appends one four-cell log row, and preserves the approved fingerprint. It does **not** execute acceptance tests, stage files, or commit. Run at most one `--complete` per plan at a time, never from parallel sessions: atomic replacement is not a concurrency lock.
   - **No hand-editing T/R progress or log:** Never manually edit `Tn` acceptance checkboxes, `**Progress:**`, `Rn` checkboxes, or `Tn`/`Rn` rows in `## Implementation and verification log`; use `--complete`.
   - **Manual non-task updates:** Still update `## Specification changes`, `## Verification and definition of done`, `## Escalations` (when blocked) manually.
   - Stage explicit task paths only (plus the plan's `history/<slug>.md` sidecar when it has one), commit using `{slug} {ID}: {summary}`, and run `bun run git:land plan/<slug>`. On `BLOCKED`, stop and report the message, unless the output ends with `REMEDY: agent:`, which you follow once ([§ Wrapper remedies](references/reporting.md#wrapper-remedies)). For sync, explicit-path `git add`, `git commit` and land, follow root `AGENTS.md` § Git workflow "Git write denial and approval".
8. **Next item.** Return to step 2 with a fresh, narrow orientation; carry no earlier file contents forward unless the next task depends on them.

A `T` task never merges or refreshes `main`; one blocked on a change in `main` escalates. Do all unchecked `main-conflict` R entries in one merge of `main`, as in [WORKFLOW](../../docs/WORKFLOW.md#corrections-archives-and-in-flight-branches).

## Stop and escalate

Before stopping, triage the blocker under the [reporting contract](references/reporting.md#triage-before-stopping): fix what you may fix and continue, and never stop with only "stopped". Stop the affected task when status or prerequisites are invalid, a requirement is ambiguous, actual code conflicts with the plan, a material API/schema/security/design choice is missing, scope expands, or verification cannot complete. For an ordinary blocker, use `bun run plans:task <plan> --escalate <ID> --reason '<conflict and impact>' --question '<decision needed>' --evidence '<observed evidence>'`. Use [references/escalation-format.md](references/escalation-format.md) for **evidence, exact conflict, impact, and decision needed**. Leave plan status `ready` and task unchecked, commit and land the escalation record, and end the loop: report completed items, the blocker and the decision needed.

For environment, tool or file blockers, apply [denial recovery](references/denial-recovery.md) before escalating. Record confirmed environment blockers using the one-line environment format in [escalation-format.md](references/escalation-format.md), including `**Environment evidence:**`.

For a coverage question, ask the requester or maintainer about the specific risk and recommend a scope.

## Transition to `implemented`

Only after **every** task (`T1..Tn`) and `## Specification changes` / `## Verification and definition of done` items are satisfied and **all** `Verification Commands` from `AGENTS.md` (excluding any `**Environment check:**` entry) pass:

1. Run the completion gate:
   ```sh
   bun run plans:review check specification/plans/<name>.md --require-ready
   bun run plans:task specification/plans/<name>.md --check-complete
   bun run plans:check specification/plans/<name>.md
   ```
2. Run `bun run plans:task specification/plans/<name>.md --mark-implemented --agent '<Agent>' --model '<actual model>'`. The gate updates the index status. Commit as `{slug} plan: mark implementation complete` and `bun run git:land plan/<slug>`.
3. **Start the independent audit automatically.** `/verify-implementation` must run in a fresh context, never this implementing conversation; the same agent product and model are allowed.
   - If the harness lets you start a new independent session (for example Claude desktop's start-session tool), start one now with the prompt `/verify-implementation specification/plans/<name>.md` and report its link.
   - Otherwise end your report with the line `NEXT: /verify-implementation specification/plans/<name>.md`. The calling session should invoke that skill straight away; it runs in its own forked context, which counts as fresh.

## Response

Work open R items before T tasks; an R item restores an approved criterion and does not alter normative scope. Checkbox and progress state is fingerprint-neutral. Normative design changes return to the specification workflow; only the maintainer records a wording correction through the amendment procedure in `docs/WORKFLOW.md`. Do not invoke amend as an agent.

Use [assets/task-report.md](assets/task-report.md) with the five sections of the [reporting contract](references/reporting.md): per-task blocks and fixed blockers under Done, `**Plan outcome:**` under Outcome, escalations as question blocks under Needs your decision, and `NEXT: /verify-implementation …` or the started session's link under Next.

## Permissions

Commands it may request: `plans:task` (scope, completion, mark-implemented), `plans:review check`, `plans:check`, `verify`, an applicable consumer environment check and an applicable consumer `plans:baseline`. Write boundary: approved task paths and lifecycle records. This skill's frontmatter grants no tools; project settings and higher-priority rules decide access, and no grant widens this phase's authority.
