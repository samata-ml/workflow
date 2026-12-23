# Agent operating instructions

## Verification Commands

- `bun run plans:check [plan]`
- `bun run plans:records <command> [options]`
- `bun run plans:task [plan] [options]`
- `bun run plans:review <command> [options]`
- `bun run plans:close <command> [options]`
- `bun run plans:baseline`
- `bun run git:sync <target>`, `bun run git:land <target>`, `bun run git:status`, `bun run git:release`, `bun run git:tidy`
- `bun run skills:test`
- `bun run release:test`, `release:rehearse`, `release:scan`
- `bun run github:test`, `bun run github:verify <command>`, `community:test`
- `bun run format`, `format:check` (maintainer/CI/baseline only)
- `bun run verify`
- `date -u '+%Y-%m-%dT%H:%M:%SZ'`

## Test coverage

Reuse tests that already cover the changed behaviour. Add focused cases for uncovered requirements and credible regressions. Preserve existing assertions, honour explicit coverage requirements, and run all required verification. Ask the requester or maintainer about any material coverage question.

## Specification Paths

Read `specification/README.md` and `specification/plans/README.md` only for plan, review, closure or specification-document work. Other tasks need neither.

## Git workflow

`.githooks/pre-commit` formats staged files automatically and `bun run git:land` enforces formatting. Agents do not run formatters in routine tasks.

Git allows a branch to be checked out in only one worktree, so agents never check out the shared branches (`main`, `plan/<slug>`). Each session commits on its own session branch and lands its commits on the shared branch by fast-forward.

- **One session, one worktree.** Run every agent session in its own worktree on its own session branch (Claude desktop creates `.claude/worktrees/<name>` on `claude/<name>`; otherwise `git worktree add -b session/<name> .worktrees/<name> main`). Create session worktrees only under `.worktrees/` or let the app create them. A detached-`HEAD` worktree (Codex) gets a `session/<name>` branch from `git:sync` or `git:land`. The primary checkout stays on `main` for the maintainer. Never `git switch` to `main` or `plan/<slug>` in a session worktree.
- **Target branch.** In the pull-request lane (`.github/pr-evidence.json` on `main`), a plan targets `plan/<slug>` from authoring (`bun run git:sync plan/<slug> --create`) and other work stays on its session branch for a pull request. In the private lane, specification-only work (plan authoring and review until implementation, `docs: …`) targets `main`; once a plan has `plan/<slug>`, all its work (`{slug} T{n}: …`, `R{n}`, re-review, `{slug} closure: …`) targets it, and `implement` creates it with `git:sync plan/<slug> --create`. Other work stays on the session branch until the maintainer approves landing it on `main`.
- **Start:** `bun run git:sync <target>` rebases the session onto the target's tip.
- **Commit your own work.** Commit every path the session created, changed or deleted, staging explicit paths only (never `git add -A`, `git add .` or `git add -u`). Leave changes made by others uncommitted and list them in the report. `review-codebase` never changes Git state and leaves authorised stubs for the next `create-plan`.
- **Land:** `bun run git:land <target>` after each commit that the next session needs, and always before the session ends. It rebases onto the target and fast-forwards it wherever checked out, and refuses non-specification paths on `main` without `--maintainer-approved` (in the pull-request lane, `main` always: hand off the branch and head), to overwrite uncommitted changes in the target's worktree, or to continue a conflicting rebase. On `BLOCKED:`, stop and report with a question or handoff ([reporting contract](global-skills/implement/references/reporting.md)); do not work around it. Exception: when the output ends with a `REMEDY: agent:` line, do exactly what it says, at most once per command, then continue; a repeated `BLOCKED:` stops. Add `--final` to the session's last land so `git:tidy` treats the worktree as finished; a later commit cancels it.
- **Git write denial and approval.** Read the outcome of `git:sync` and `git:land` from the first output line that begins with `GIT WRITE DENIED:` or `BLOCKED:`: Bun echoes `$ <command>` first and may add its own `error: script … exited with code 1` line. Both exit `1` and come only from those wrappers. `GIT WRITE DENIED:` marks a recognised OS write denial in one mutating Git step. Any `BLOCKED:` line stops the session, even when an approved retry might succeed, unless the output ends with a `REMEDY: agent:` line followed once as above (`GIT WRITE DENIED:` never carries one). For explicit-path `git add` and `git commit`, which the wrapper never runs, the denial evidence is a single `fatal:` or `error:` line ending in `Operation not permitted`, `Permission denied` or `Read-only file system`; every other failure is a stop. When the sandbox puts a required Git write outside the writable roots, request the host's per-command approval first; after a failure, confirm the sandbox caused it. Snapshot the state before any write and compare afterwards: replay once only when the state is unchanged or a completed step is verified; stop on unexpected refs, rebase or merge markers, index or worktree changes, lock contention or a moved target. On refusal, stop and report who denied it; a refusal authorises no other route. Without an approval mechanism, hand the operator the exact command and worktree. Never add writable roots, `--add-dir` or persistent grants. Details: `templates/agent-permissions.md` § Git write recovery.
- **Integration.** In the pull-request lane the maintainer merges `plan/<slug>`'s pull request after closure, refreshing it with `--refresh-from-main` when `main` has moved. In the private lane, integrating `plan/<slug>` or other non-specification work into `main` needs maintainer approval: from a session synced to that branch, run `bun run git:land main --maintainer-approved` (no prior `git:sync main`, so the land records it). The approved land also cleans up the plan's finished worktrees and branches, including for an agent told "integration approved" (`--no-cleanup` skips it), and never removes the calling worktree. A refreshed workflow plan uses the pinned publication in `docs/WORKFLOW.md`. Agents never pass `--worktree` themselves: they only reproduce a wrapper's `REMEDY:` command, or the `--worktree <absolute session root>` form, in an operator handoff. On a conflict, report it. Detail: [docs/WORKFLOW.md](docs/WORKFLOW.md#what-agents-do-with-git-and-what-you-do).
- **Clean-up.** `git:tidy` proves integration by ancestry. Agents do not remove their own worktree, since the harness owns it, and do not run `git:tidy`. The maintainer archives finished sessions and runs `bun run git:tidy [--apply]`. If a shared branch is stuck in an old worktree, `bun run git:status` shows where and `bun run git:release` in that worktree frees it. Detail: [docs/WORKFLOW.md](docs/WORKFLOW.md#what-agents-do-with-git-and-what-you-do).
- Never reset, clean, stash or overwrite changes made by others, rewrite shared branches, add remotes or push.

## Gate rules

Formatting is performed by the staged-file hook and enforced by `bun run git:land`; routine task verification does not invoke formatters.

New reviews use a link-target-neutral v2 fingerprint; existing stamps remain valid. Closure proves relocation separately and preserves protected citations with a validated archive receipt. Only the maintainer invokes `plans:review amend` for an authorised wording correction; agents hand off the exact command in `docs/WORKFLOW.md`. Changes to behaviour, API, security or scope return to the owning specification workflow. For a refreshed workflow plan, approve each pinned refresh and pinned fast-forward publication separately, with the holder interval described there.

Use `bun run plans:task <plan> --verify <ID>` for the recorded repository verification and pass `--use-verification` to completion. Include other acceptance evidence with `--evidence`.

Use the Bun wrappers instead of direct Python commands. Before staging a task or review fix, run `bun run plans:task <plan> --check-scope --task <ID>`; after verification passes, complete it via `bun run plans:task <plan> --complete <ID> --agent '<Agent>' --model '<actual model>' --evidence '<summary>'` rather than hand-editing task/R progress, checkboxes or log rows. `bun run plans:baseline` tests the consumer JUnit wrapper CLI; root workflow verification remains Python (`bun run verify`). Sessions take their skills from this clone through the isolated session profile (`docs/isolated-session-profile.md`), so edits to `global-skills/` affect your own sessions immediately.

Archive requests through independent closure and `bun run plans:records reconcile`. Keep agreed deferred work in `specification/plans/BACKLOG.md` and human actions in the project human queue.

## Shell and permissions

Invoke each registered command from the repository root as one standalone tool operation, with no chains, subshells, pipelines or redirections; run any follow-up read or filter as its own operation. Repository-owned scripts such as `verify` compose their own checks. Permissions come from file-tool rules, the shell sandbox, these instructions and the validation gates; settings never enforce the current branch or skill phase.

`.claude/settings.json` is the intended policy (maintainer decision of 2026-11-29): blanket `Bash` and `Bash(bun *)` allows, asks for destructive Git commands, denies for `rm -rf` and commits that skip hooks, and the sandbox enabled with `allowUnsandboxedCommands: false`. Zero prompts are not promised. The Codex launch (`codex --sandbox workspace-write --ask-for-approval on-request`, no `--add-dir`), the Antigravity settings, the review fallback and a trusted candidate profile are in `templates/agent-permissions.md`. Profile setup (`scripts/dev/profile-skills.py`), cache provisioning and integration are maintainer-run and never widen routine write roots. Public upstream declarations may be inspected per the audit bridge; private upstream discovery is prohibited.

A registered verification command that fails with an OS write denial (`Operation not permitted`, `Permission denied`, `Read-only file system` naming a path), or whose output claims a tool or file is missing, is checked read-only first with file tools, never by running the tool. If the sandbox caused it, request the host's per-command approval for that one command and replay it once; otherwise hand the operator the exact command and directory. Stop on an explicit refusal. Escalate only a confirmed gap, with `**Environment evidence:**` in the one-line `## Escalations` item. Never add writable roots, `--add-dir`, persistent or prefix grants, or change settings. Network, socket and Git denials are outside this rule. Procedure: `global-skills/implement/references/denial-recovery.md`; see also `templates/agent-permissions.md` § Verification command denial recovery.

## Reporting

Before any stop, triage the blocker, and fix what you may fix. Every stop, and every session end, follows [global-skills/implement/references/reporting.md](global-skills/implement/references/reporting.md): question format, operator handoff and the five end-of-session sections. A wrapper `REMEDY: <actor>: <text>` line says who acts; follow a `REMEDY: agent:` line once, never `--maintainer-approved` or a settings change.

## Model routing

| Status / operation                     | Skill                   | Claude frontmatter   | Antigravity profile |
| -------------------------------------- | ----------------------- | -------------------- | ------------------- |
| `stub`, `draft`                        | `create-plan`           | opus, high           | Architect           |
| `ready-for-review`                     | `verify-plan`           | opus, extra, fork    | Auditor             |
| `ready`, review fixes in `implemented` | `implement`             | sonnet, medium, fork | Builder             |
| `implemented`                          | `verify-implementation` | opus, high, fork     | Auditor             |
| Ad hoc audit                           | `review-codebase`       | opus, high, fork     | Auditor             |
| Optional existing-plan orchestration   | `finalise-plan`         | sonnet, medium       | N/A                 |
| All statuses                           | `codebase-scout`        | haiku, read-only     | Scout               |

`create-plan` develops plans, `verify-plan` independently reviews them, `implement` executes eligible tasks, and `verify-implementation` audits and closes them. `review-codebase` reports findings by default and emits new stubs only when authorised. `finalise-plan` optionally coordinates fresh `create-plan` and `verify-plan` sessions for one existing plan, each delegate following its own routing, and never implements. `codebase-scout` provides read-only evidence.
