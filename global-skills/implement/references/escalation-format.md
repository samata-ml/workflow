# Escalation format for planning agents

Use this when an implementation task cannot proceed under the approved contract.

```md
**Plan:** specification/plans/<name>.md
**Task:** Tn
**Blocker:** <one-line summary>
**Context:** <what you were doing, what you found and why it matters; readable without the transcript>
**Evidence:** <exact path and code location, error message, or behaviour actually observed>
**Environment evidence:** (environment blockers only) <the exact registered command; the verbatim failing lines (redacted); the path checked and the result; the writable-root comparison; how a sandbox denial was ruled out (replay result, refusal, or no denial shape)>
**Conflict:** <specific approved decision, invariant, dependency, scope or acceptance criterion affected>
**Impact:** <what will fail or change if not resolved>
**Decision needed:** <one precise question for the planning agent / user>
**Options:** <at least two, each `<letter> — <what happens> · trade-off: <cost or risk>`; do not silently choose>
**Recommendation:** <letter>, because <reason>
**If no answer:** <what stays blocked and what work is kept>
**Work completed:** <changed files, checks already run and outcomes>
```

The question fields follow the [reporting contract](reporting.md#question-format).

`**Environment evidence:**` is required when the blocker says the environment, a tool or a file is missing or misconfigured, and an environment escalation without it is incomplete. See [denial recovery](denial-recovery.md) for the procedure that produces it.

## Record other blockers

Run `bun run plans:task <plan> --escalate <ID> --reason '<conflict and impact>' --question '<decision needed>' --evidence '<evidence and work completed>'`. The gate records the open escalation and log entry together. Stop the blocked task. After the maintainer answers, record the resolution and check the escalation box as part of the authorised follow-up. Invalidate and independently review any normative plan revision. Leave plan status `ready` unless an authorised planning revision changes it to `draft`. Preserve all partial work unless the user instructs otherwise.

## Record an environment blocker

Put the full block above in the session report. In the plan, record exactly one line under `## Escalations`, with no line breaks (`plans:check` rejects anything else): `- [ ] **E<n> (<ID>):** <Blocker> — **Decision needed:** <question>`. `<n>` is one more than the highest existing E number. For an environment blocker, insert ``**Command:** `<command>` `` and then `**Environment evidence:** <evidence>` before `**Decision needed:**` on the same line. `<command>` is the exact command as registered in the target `AGENTS.md` Verification Commands (for the environment check, the command in its `**Environment check:**` entry), never one derived from the failing output. Write each verbatim failing line in backticks separated by `/`, then the path checked and result, the writable-root comparison and how a sandbox denial was ruled out, separated by `; `. Example:

```md
- [ ] **E1 (T1):** Emscripten reported missing at the documented location — **Command:** `bun run check:test-environment` — **Environment evidence:** `found no emcc on PATH` / `emcc: Permission denied`; `ls -ld /home/dev/emsdk` shows the SDK present; denied path is outside the writable roots; approval refused by the maintainer, so no replay ran — **Decision needed:** Should the maintainer install or relocate the SDK cache so the check can pass?
```

Then add one log row whose Task cell is `Implement` (from `implement`) or `Review` (from `verify-implementation`), refresh `Updated` in UTC, commit and land, and stop the blocked item. Never put secrets in the entry. Leave plan status `ready` (or `implemented`, for `verify-implementation`) unless an authorised planning revision changes it. Preserve all partial work unless the user instructs otherwise.

## Item ID

`<ID>` names the item the blocker stops, so `task_gate.py` blocks exactly that item. In `implement` it is the `Tn` or `Rn` being worked on; for a step 3 environment-check failure it is the item that `plans:task` selected in that step. In `verify-implementation` it is the `Tn` whose `Verification` field lists the failing command, when exactly one does; otherwise (the environment check, a command no task lists, or several tasks) it is the last `Tn` in plan order.

## Resolving an environment blocker

An open environment item (one carrying `**Environment evidence:**`) is resolved by evidence, not by a planning revision. At session start, after `bun run git:sync plan/<slug>` and, in `implement`, `plans:review check --require-ready`, and before `plans:task` or any audit command, rerun exactly the `**Command:**` of each open environment item, applying [denial recovery](denial-recovery.md). This happens once per session, not before each loop item. When the rerun command is the environment check and it passes, that run is the session's one environment-check run.

- An item whose `**Command:**` is missing or is not a registered command is never rerun: report it and stop.
- If the command passes, tick the item to `- [x]`, append ` Resolved <UTC>: <command> passed.` to the same line, add a log row (`Implement` or `Review`), commit as `{slug} {ID}: resolve environment blocker E<n>` (`implement`) or `{slug} review: resolve environment blocker E<n>` (`verify-implementation`), land on `plan/<slug>`, then continue.
- If it still fails, the item stays open: report it again and stop, adding no new item.
- Items without `**Environment evidence:**` are never ticked by a rerun.
