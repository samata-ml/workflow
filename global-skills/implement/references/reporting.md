# Agent reporting contract

Every lifecycle skill (`create-plan`, `verify-plan`, `implement`, `verify-implementation`, `finalise-plan`, `review-codebase`) follows this contract when it stops and when it ends a session. Skills add only their own placement notes.

## Triage before stopping

Before any stop, sort the blocker into exactly one class.

- **Self-fixable.** The agent has the permission and the fix is within the task. The named cases: an in-scope verification failure, within the two-substantive-attempts limit; a `--check-scope` `BLOCKED:` scope or hygiene finding, or a `WARNING:` path, on paths the session itself edited (fix or revert it, or justify a warning in evidence, as `implement` step 7 says); a `plans:check` error in a plan the session is authoring; a recognised verification-command denial, or `GIT WRITE DENIED:`, with per-command approval available ([denial recovery](denial-recovery.md) and root `AGENTS.md` "Git write denial and approval", one verified replay); a `REMEDY: agent:` line. The agent fixes it and continues. It is not reported as a blocker; mention the fix under Done.
- **Hard stop.** A `BLOCKED:` from `git:sync` or `git:land`, or a refusal from an eligibility gate (`plans:review check --require-ready`, `plans:task` selection or `--complete`), unless its output ends with `REMEDY: agent:`; a `BLOCKED:` repeated after following an agent remedy; an explicit approval refusal. Any other refusal follows the owning skill's existing rule. Never work around it. Stop and report it with a question block, a handoff block, or both.
- **Decision.** Ambiguity, a conflict with the plan, a scope change, a missing design choice, or a `REMEDY: decision:` line. Stop that item and ask with a question block. Delegated phases write it into their `- **Blocking:**` line.
- **Operator action.** A step only a person can take, or a `REMEDY: operator:` line. Stop that item and give a handoff block.

Rule: **a stop is never the whole report.** Every hard stop, decision or operator action ends with a question block, a handoff block, or both. "Stopped", "blocked" or "ready to land" on its own is not a report.

## Question format

```md
**Question:** <one sentence>
**Context:** <what you were doing, what you found and why it matters; readable without the transcript>
**Options:**

- A — <what happens> · trade-off: <cost or risk>
- B — <what happens> · trade-off: <cost or risk>

**Recommendation:** <letter>, because <reason>
**If no answer:** <what stays blocked and what work is kept>
```

Give at least two options. Number several questions `Q1`, `Q2` and so on. Where the harness has a question tool and the user answers it in the session, fold the answer in and do not repeat the question in the report. The plan's [escalation format](escalation-format.md) uses the same fields.

## Operator handoff format

Start with `**You need to:** <what and why>`, then numbered steps:

- Each step names the absolute directory (`In <absolute path>:`), gives exactly one command in its own fenced `bash` block with no `$` prompt and no unfilled placeholder, and states the expected output (`Expect: …`).
- The last step says how to resume, for example `Reply "landed" and I will continue with T4`, or the exact skill invocation for a fresh session.
- Never tell the operator to `git switch` inside a session worktree or to move the primary checkout off `main`. To land work, give the wrapper command and the worktree it runs in.
- Use the paths the harness or the wrapper's `worktree:` line reports, never guessed ones. When a wrapper printed a `REMEDY:` line, copy its command unchanged.

Worked example: landing onto `main` after a sandbox denial.

**You need to:** land T3 onto `main`. The sandbox cannot fast-forward `main` in the primary checkout, so the land must run outside it.

1. In the primary checkout, `/Users/me/Sites/project`:

   ```bash
   bun run git:land main --worktree /Users/me/Sites/project/.claude/worktrees/brave-lovelace-1a2b3c
   ```

   Expect: `OK: landed 1 commit(s) on main in /Users/me/Sites/project at <sha>`.

2. Reply "landed" and I will continue with T4.

## End-of-session report

Every lifecycle skill ends a session with these headings, in this order. Write an empty section as `None.`; never leave it out.

```md
## Outcome

<one line: completed, or stopped at <item> because <reason>>

## Done

<changes, commits, where they landed, verification commands and results; blockers fixed under triage>

## Needs your decision

<question blocks, or None.>

## Needs your action

<handoff blocks, or None.>

## Next

<the exact next invocation or NEXT: line, or None.>
```

The `NEXT: <invocation>` line stays inside `## Next`. Per-skill placement:

- `implement`: the per-task blocks from [`task-report.md`](../assets/task-report.md) under Done; `**Plan outcome:**` under Outcome; escalations as question blocks under Needs your decision; `NEXT: /verify-implementation …` or the started session's link under Next.
- `verify-implementation`: the requirement audit, commands and results, and R items under Done. In the private lane, the integration request goes under Needs your action as a handoff: reply "integration approved", or run `bun run git:land main --maintainer-approved --worktree <absolute verifier worktree>` in the primary checkout; the verifier's worktree is synced to `plan/<slug>`. Agents never pass `--worktree` in their own commands, and only quote it in this handoff. In the pull-request lane (`.github/pr-evidence.json` on `main`), the handoff names `plan/<slug>` at `<head sha>` and `Plan: <archived path> <verified hash>` instead, and the maintainer pushes, opens the pull request and merges it (see Pull-request lane handoffs below). The maintainer amend hand-off is also written in handoff form.
- `create-plan`: remaining blocking questions under Needs your decision; the `/verify-plan` invocation under Next.
- `verify-plan`: findings under Done; the next invocation under Next.
- `finalise-plan`: cycles, findings and the stop reason under Done; manual phase invocations under Needs your action or Next.
- `review-codebase`: the findings table under Done; authorised stubs under Next.

**Pull-request lane handoffs.** Work with no plan (docs, request decisions) goes under Needs your action as the session branch at its head SHA, based on `main` at the base SHA, with `Plan: none` or the plan path. Plan work after closure is `plan/<slug>` at its head SHA with `Plan: <archived path> <verified hash>`. Plan phases before closure (`create-plan`, `verify-plan`, `implement`) give no pull-request handoff: the work lands on `plan/<slug>` and `NEXT:` names the next phase, which syncs to `plan/<slug>`. When `verify-implementation` finds local `main` is not an ancestor of `plan/<slug>`, it stops before its audit and hands off four numbered steps, each run in the primary checkout:

1. `git -C <primary> pull --ff-only origin main`.
2. `git worktree add -b session/refresh-<slug>-<main short sha> <primary>/.worktrees/refresh-<slug>-<main short sha> main`.
3. `bun run git:sync plan/<slug> --refresh-from-main --maintainer-approved --expect-plan <full plan oid> --expect-main <full main oid> --worktree <primary>/.worktrees/refresh-<slug>-<main short sha>`, with both object IDs read with `git rev-parse`, which the maintainer re-reads just before running it.
4. Reply "refreshed", or paste the `BLOCKED:` output.

After "refreshed" the verifier runs `git:sync plan/<slug>` and audits at the new head. After a code-conflict `BLOCKED:` it records one `main-conflict` R entry per path and `NEXT:` is `implement`. The maintainer then pushes, opens the pull request, merges it and runs `git -C <primary checkout> pull --ff-only origin main` with the absolute path filled in.

## Wrapper remedies

When `git:sync`, `git:land` or `plans:task` refuse at a listed site, the last stderr line is `REMEDY: <actor>: <text>`, after the unchanged `BLOCKED:` or `GIT WRITE DENIED:` line. `<actor>` is exactly one of:

- `agent`: the session may resolve the refusal by doing exactly what the remedy says, **at most once per command** per session. It authorises only what it states, using registered Verification Commands and explicit-path `git add` / `git commit`, and keeps every rule that already applies to those steps (`--check-scope` before staging plan-task paths, the commit-subject rule, `--complete` before committing a task). It never authorises `--maintainer-approved`, a branch switch, reset, stash, clean, settings or permission change, or work on paths that are not the session's own. If the rerun prints any `BLOCKED:` again, that is a hard stop.
- `operator`: write a handoff block from the remedy, copying its command and directory.
- `decision`: write a question block from the remedy.

`GIT WRITE DENIED:` never carries an `agent` remedy. A refusal without a `REMEDY:` line keeps its existing class: a hard stop for `git:sync`, `git:land` and the eligibility gates, reported with a question or handoff block; resolve-it-yourself where a skill already says so. A `BLOCKED:` resolved by a followed agent remedy is reported under Done and is not a `BLOCKED` result, including in a delegated receipt, so the `finalise-plan` loop stops only on an unresolved `BLOCKED`.

Sites (site: refusal → actor, what to do):

- G1: any `GIT WRITE DENIED:` during `git:sync` or `git:land` → operator. Approve the one command for a single replay, or hand off the command and worktree.
- G2: `git:land main` with non-specification paths and no approval → decision. Ask for maintainer approval; once given, the approved land runs with `--maintainer-approved`. In the pull-request lane `git:land main` is refused with an operator remedy, so hand off the branch instead.
- G3: `git:land` fast-forward failed in the target's holder worktree → operator. Hand off: inspect and resolve the holder's changes, then rerun the land in the session worktree.
- G4: `git:sync` / `git:land`: tracked changes uncommitted in the session worktree → agent. If every listed path is the session's own, commit them under the normal rules and rerun once; otherwise stop and report the paths.
- G5: rebase or Git state needs inspection → operator. Hand off inspection of `git -C <root> status`; the wrapper does not clear it.
- P1: `plans:task`: item blocked by an open escalation → decision. Ask for the answer to the open `## Escalations` item.
- P2: `plans:task`: plan status not eligible for implementation → operator. Hand off the skill the status needs (`/create-plan`, `/verify-plan`, `/verify-implementation`), or none for an archived plan.
- P3: `plans:task`: unmet prerequisites → agent. Run `bun run plans:task <plan>` to select the next eligible item, unless the requester named this item; then stop and report.
- P4: `plans:task`: item already complete → agent. Run `bun run plans:task <plan>` to select the next eligible item, unless the requester named this item; then stop and report.
