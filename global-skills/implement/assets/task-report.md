# Task completion / handoff format

Use the following **response structure** for the session, following the [reporting contract](../references/reporting.md). The per-task block under `## Done` repeats for each task executed in this invocation. This is a response template, not a new file to create for each task.

```md
## Outcome

**Plan outcome:** implemented | stopped at <ID> (<reason>)

## Done

**Plan:** `specification/plans/<file>.md` (status: ready | implemented)
**Task:** Tn — <name>
**Outcome:** Complete | Incomplete | Blocked

**Changes:** `<path>` — <what changed>; `<path>` — <what changed>
**Acceptance:** <criterion and evidence>; <criterion and evidence>
**Verification:** `<actual command from AGENTS.md>` — PASS / FAIL / NOT RUN (<reason>)
**Sandbox approvals:** None, or <command> — <path> — approved replay passed / operator handoff (consumer follow-up: move that tool's cache or state into the worktree, or into a maintainer-provisioned cache root)
**Scope / risks:** None, or <specific concern>
**Next:** Tm — <name> | Run /verify-implementation | Request planning decision <exact question>

## Needs your decision

<question blocks, or None.>

## Needs your action

<handoff blocks, or None.>

## Next

NEXT: /verify-implementation specification/plans/<file>.md
```

Use the `NEXT:` line only when the plan is implemented and you did not already start the audit in a new session; otherwise write `None.` or the started session's link.

Rules: no invented execution results; mention any relevant dirty worktree changes, skipped checks, or unverified claims. Prefer direct statements over lengthy retellings of the plan.

For adopted repositories, include the recorded `bun run verify` result alongside manually observed acceptance checks.
