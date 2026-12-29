# Working with agents: a guide for the maintainer

## Formatting rollout

The tracked `.githooks/pre-commit` formats staged content without stashing, and `bun run git:land` checks changed files before landing. Maintainers adopt the hook and run the one-time baseline separately in each consumer using [the formatting runbook](consumer-adoption.md#formatting-and-baseline-adoption). Set `core.hooksPath` to `.githooks` with `git config core.hooksPath .githooks` only after adoption, start agent sessions through the [isolated session profile](isolated-session-profile.md), then record the final integrated baseline SHA in `.git-blame-ignore-revs`.

This guide explains how you, the human, use the agent workflow to plan, review, implement and close changes in `agent-workflow`, `web-ml` and `samata-ml`. Agents follow the stricter rules in each repository's `AGENTS.md`; you do not need to read those to use the workflow.

## The three repositories

| Repository       | Role                                                                                                                                                                                                               | Owns                                                                                           |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------- |
| `agent-workflow` | The shared tooling: lifecycle skills, gate scripts, the `codebase-scout` subagent and `AGENTS.md` templates. `scripts/dev/profile-skills.py` links the skills into an isolated session profile's `.agents/skills`. | How agents plan, review, implement and commit.                                                 |
| `web-ml`         | A general-purpose library for training machine-learning models across Web Workers in the browser.                                                                                                                  | All training, evaluation, metrics, cross-validation, preprocessing for models and diagnostics. |
| `samata-ml`      | A web app that helps non-technical users train models on CSV files. It consumes `web-ml`.                                                                                                                          | UI, state, storage, content, data ingestion and display.                                       |

**The boundary rule.** `web-ml` owns model computation. When `samata-ml` needs a library capability, its planning agent files an `open` request and plans the integration. In an adopted installation the request goes into the ignored `specification/requests/.pending/` directory in the registered primary `web-ml` checkout, even from a nested `samata-ml` worktree. The agent reports the final body path `specification/requests/<basename>` and links to the durable decision path for that request’s format. `web-ml` reads the submission and decides against its own vision and public contracts. Both repositories' `AGENTS.md` state the boundary, and the plan reviewer treats a breach as a major finding.

In a standalone `web-ml` planning session, run `/create-plan specification/requests/<basename>` for a specific request or `/create-plan` to pick up the first tracked `open` request, then the first eligible inbox file by filename. The skill syncs to `main` and imports a pending body into the session worktree. Keep `main` checked out in the primary `web-ml` checkout throughout intake. Record and verify the decision as described in [Request and backlog lifecycle](#request-and-backlog-lifecycle). Leave the ignored original in place until the maintainer verifies the landed decision and chooses to remove it.

Activate `web-ml` intake before enabling submission in `samata-ml`. The [consumer adoption guide](consumer-adoption.md#4-pending-upstream-requests) covers the ignore rule, installation-specific path and migration of old untracked requests. Installations without the pending inbox rules keep their existing workflow.

## The plan lifecycle

Every non-trivial change is a plan in `specification/plans/<slug>.md`, moving through six statuses:

```text
stub ──/create-plan──▶ ready-for-review ──/verify-plan──▶ ready ──/implement──▶ implemented ──/verify-implementation──▶ archived
          ▲                                    │ changes requested                     ▲    │ review fixes (R items)
          └────────────────────────────────────┘                                       └────┘
```

| Step                 | You type                                              | The agent                                                                                                                                       | You then                                                              |
| -------------------- | ----------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- |
| Find work (optional) | `/review-codebase [path] [--emit-stubs]`              | Audits the code against its specification and reports findings; with `--emit-stubs`, writes stub plans.                                         | Pick a stub.                                                          |
| Plan                 | `/create-plan <idea, stub path or request path>`      | Writes the plan, asks you any blocking questions in the same session, and submits it as `ready-for-review`.                                     | Answer its questions. Nothing else.                                   |
| Review the plan      | `/verify-plan specification/plans/<slug>.md`          | Independently checks the plan against the code, then approves it (`ready`) or requests changes (`draft`).                                       | If changes were requested, run `/create-plan` on the plan again.      |
| Implement            | `/implement specification/plans/<slug>.md`            | Runs every task in order with its gates, commits each one to `plan/<slug>`, marks the plan `implemented`, then starts `/verify-implementation`. | Wait. It stops early only on a blocker, which it records in the plan. |
| Audit and close      | Started automatically (or `/verify-implementation …`) | Audits the diff line by line. It either archives the plan or records review fixes (R items) and restarts `/implement`.                          | Approve integration into `main` when asked.                           |

**Finalise an existing plan (optional).** `/finalise-plan specification/plans/<slug>.md [--max-cycles N]` takes one existing plan and coordinates fresh author and reviewer sessions, each in its own worktree and session branch, checking what each landed before starting the next. It runs at most N review cycles (default 5) and stops at independently verified `ready`, or reports the current state and why it stopped. It never implements. Where the host cannot start isolated sessions it gives you the exact manual phase to run. If a draft records blocking questions, answer them in a standalone `/create-plan <plan-path>` session, then re-invoke `/finalise-plan`: it accepts no answers. A session whose `git:land` is `BLOCKED` stops the loop, unless a followed `REMEDY: agent:` line cleared it.

**In the pull-request lane** (see [What agents do with Git](#what-agents-do-with-git-and-what-you-do)), `plan/<slug>` exists from the first authoring session, so `/create-plan`, `/verify-plan`, `/finalise-plan`, `/implement` and `/verify-implementation` all work on that branch and never land on `main`. `/verify-implementation` closes the plan on `plan/<slug>`, and the plan then reaches `main` in one pull request after closure.

Run each step in a **new session**. Reviews must not happen in the conversation that wrote the plan or the code. The same model is fine.

## Running sessions

**In the Claude desktop app**, start each step as a new Code session in the repository with worktrees enabled. The app gives every session its own worktree and branch, which is what the workflow expects. `implement` and `verify-implementation` start the next session themselves where the app allows; otherwise they end with a `NEXT:` line telling you what to run.

**In Codex, Antigravity or a terminal**, create a worktree per session first:

```bash
git worktree add -b session/<name> .worktrees/<name> main
```

Run several sessions at once only when they work on **different plans**. Two sessions on the same plan collide. `--complete` re-checks eligibility and scope, ticks only that item's acceptance criteria and `Progress` (or `Rn` checkbox), refreshes `Updated`, appends one four-cell log row, and preserves the approved fingerprint. It does **not** execute acceptance tests, stage files, or commit. Run at most one `--complete` per plan at a time, never from parallel sessions: atomic replacement is not a concurrency lock.

## What agents do with Git, and what you do

Git allows a branch to be checked out in only one worktree. That is why agents used to fail with "branch is already checked out" when a previous session still held `main` or `plan/<slug>`. Agents now never check out those shared branches:

1. Each session commits on its own session branch.
2. `bun run git:sync <target>` brings the session up to date with its target.
3. `bun run git:land <target>` fast-forwards the target (`main` for specification-only work, `plan/<slug>` for an approved plan's work) wherever it is checked out.

**Two lanes.** A repository whose local `main` branch holds `.github/pr-evidence.json` is in the **pull-request lane**; every other repository is in the **private lane** and works as described below. The wrapper reads only that file in the tree of the local `main` (no network, no remote ref, no setting), so the lane is versioned and the same in every clone. In the pull-request lane no wrapper moves `main`: `git:land main` is refused, with or without `--maintainer-approved`, and so is the pinned publication. Everything else (`git:sync`, `git:land plan/<slug>`, `git:land <session branch>`, `git:status`, `git:release`, `git:tidy`) behaves as in the private lane. `git:sync main` and `git:sync plan/<slug> --create` add a `NOTE:` when `refs/remotes/origin/main` shows that local `main` is behind GitHub.

In the pull-request lane, `create-plan` creates `plan/<slug>` when it first writes a plan (`bun run git:sync plan/<slug> --create`, which no longer needs the plan on `main`), and every later phase lands on that branch: authoring, plan review, the `finalise-plan` loop, implementation, review fixes and closure. Closure happens on `plan/<slug>` before the plan's one pull request. Work with no plan, such as docs or request decisions, stays on its session branch and gets its own pull request. Agents hand the maintainer the branch, its head commit and the base commit; they never push, open pull requests or merge.

**Your jobs in the pull-request lane:** push the branch, open the pull request, write the PR-Evidence and merge it as described in [Pull requests and merge evidence](#pull-requests-and-merge-evidence), then update local `main` with `git -C <primary checkout> pull --ff-only origin main`. The pull is needed because `git:sync main` rebases onto local `main`. If `main` moved while the branch was open, bring the plan branch up to date first with `--refresh-from-main` ([Corrections, archives and in-flight branches](#corrections-archives-and-in-flight-branches)). After the merge, `git:tidy` proves integration by ancestry: the merge commit makes the plan tip an ancestor of `main`, so no `agent-workflow-integrations.log` record is written or needed.

The helper refuses anything unsafe. It will not put code on `main` without your approval, overwrite uncommitted changes in another checkout, or push through a rebase conflict. When it refuses, the agent reports the reason with the exact step for you (a `REMEDY: operator:` or `decision:` line names it), or follows a listed `REMEDY: agent:` line once and continues. See the [reporting contract](../global-skills/implement/references/reporting.md).

**Your jobs:**

- **Approve integration (private lane).** When `verify-implementation` closes an ordinary non-refreshed plan, it asks you to integrate. If you agree, tell an agent "integration approved" (or run it yourself from a session synced to the plan branch):

  ```bash
  bun run git:land main --maintainer-approved
  ```

  Or run it from the primary checkout against the session with `--worktree` (a path, folder name or branch; a relative path is relative to the invoking checkout's root): `bun run git:land main --maintainer-approved --worktree <session>`. The wrapper that runs is the invoking checkout's copy, which here is `main`'s current `git_land.py`. `git:sync` and `git:release` accept the same option, and a wrapper `REMEDY:` line already carries it. Agents never pass `--worktree` themselves.

  Run it from a session synced to the plan branch, or point `--worktree` at one, without a separate `git:sync main` first, so that the land can record the integration in `agent-workflow-integrations.log` (in the common Git directory). The same approved land then cleans up after the plan, whoever runs it, including an agent told "integration approved". It removes the plan's finished workflow-owned worktrees, their session branches and the `plan/<slug>` branch once nothing depends on it, and prints a `CLEANUP:` line for each item with a restore command for every deleted branch. It never removes the calling worktree, Claude app or Codex worktrees, or any worktree with uncommitted changes or ignored files that are not on the regenerable list, and `--no-cleanup` skips it. A sandboxed session may not be able to remove worktrees outside its own; those failures print as `NOTE:` lines and `git:tidy` finishes them. This is not an agent running `git:tidy`.

  For this closure upgrade or a refreshed workflow branch, use the separately approved pinned publication below instead.

- **Archive finished sessions.** Archiving a session in its app (Claude desktop, Codex) removes its worktree, unless the app keeps it in its reuse pool or the worktree holds uncommitted changes. This is the main way to keep app worktrees from piling up. Agents never delete their own worktree, because the app owns it.

- **Tidy up weekly.** This lists finished worktrees, merged session branches and archived plan branches, and saves the list:

  ```bash
  bun run git:tidy
  ```

  Check the list, then remove what it showed:

  ```bash
  bun run git:tidy --apply
  ```

  A merged, clean worktree is not necessarily finished: a session that has just started or just landed looks the same. So tidy removes a worktree only after the session's final land (`git:land --final`) plus an hour without commits, after an hour without activity when every plan the worktree worked on is archived and integrated, or after 48 hours with no activity (change this with `--min-idle HOURS`). Each worktree records the plans it worked on in a small file in its own Git directory. The one-hour rule applies only to workflow-owned worktrees: those under `.worktrees/`, under a temporary directory such as `/tmp`, and Claude subagent worktrees (`.claude/worktrees/agent-*` on their `worktree-agent-*` branch). It never applies to app worktrees, which the app may reuse for a later session. `--apply` acts only on items from the saved list that have not changed since, and the list expires after a day. Worktrees that an app owns (`.claude/worktrees/`, `~/.codex/worktrees/`) are only reported, with a reminder to archive them in the app. To remove them anyway, add `--include-harness` to both commands. A worktree elsewhere is also only reported, and `git:sync` says so.

  Tidy deletes an archived, integrated `plan/<slug>` branch once no worktree or branch still depends on its commits, so leftovers on a rebased integration go first and the branch follows in a later pass. When it cannot prove that `main` contains an archived plan branch, it reports the branch instead: compare with `git cherry -v main plan/<slug>`, then delete it by hand with `git branch -D plan/<slug>`. Each deleted branch prints its SHA so that you can restore it with `git branch <name> <sha>`. Gitignored files in a removed worktree are deleted with it, and the dry run says how many there are and names any that are not on the regenerable list (`node_modules/`, caches and build output); add your own with `git config --add agent-workflow.tidyRegenerable <pattern>`. Every removal is appended to `agent-workflow-tidy.log` in the common Git directory.

- **Worktree location.** Session worktrees live under `.worktrees/` or are created by the app. `git:tidy` only reports a worktree elsewhere (temporary-directory and Claude subagent worktrees aside), and `git:sync` notes it. A linked worktree with a detached `HEAD` (Codex creates these) gets a `session/<name>` branch from `git:sync` or `git:land`.

- **Keep the primary checkout on `main`.** Treat the folder you cloned as read-mostly. Agents land work into it by fast-forward, so do not leave unrelated uncommitted edits in files that agents are working on.

## Maintainer-authorised standalone fixes

After the two independent implementation-review rounds, an unresolved defect is handed to you for a decision. If you choose a standalone correction before closure, this procedure records your decision for each exact committed fix without changing the review-round limit. It does not approve a new requirement or establish a cryptographic identity: changed behaviour, API, security or scope returns to the owning specification workflow. Local repository writers can forge local evidence.

Work from a clean session based on the owning `plan/<slug>` branch. For each fix, obtain its full commit OID, the current full `main` OID, the valid approved plan fingerprint, the full symbolic session ref that authored the fix, and the `Tn:N` locator of the approved task acceptance criterion it restores. The locator selects the Nth direct checkbox under that task's acceptance criteria; the verifier must read any continuation lines too. Review the exact committed diff and the maintainer decision. Replace placeholders with those reviewed values. **Only you run** this command:

```bash
bun run plans:close authorize-fix specification/plans/<slug>.md --commit <full-fix-oid> --expect-main <full-main-oid> --expect-plan-hash sha256:<approved-digest> --maintainer '<name>' --fix-session 'refs/heads/session/<fix-author>' --reason '<decision>' --criterion T1:1
```

The command creates one canonical `.record` under `specification/plans/fix-authorisations/<slug>/<fix-oid>/`; it prints its path, whose filename supplies the authorisation digest. It does not stage, commit, land or run tests. Inspect the record, explicitly stage only that path, and commit it as `<slug> review: record authorised fix`, then `bun run git:land plan/<slug>`. Repeat for a second fix with its own full OID, authoring session, criterion and reason; commit its distinct record separately. Neither record can authorise the other fix.

Start a fresh independent `/verify-implementation` session that did not implement the fixes. For each committed record, the verifier checks the exact fix diff, approved criterion and continuation, plan fingerprint, current base and recorded evidence, then runs from its own actual symbolic ref:

```bash
bun run plans:close attest-fix specification/plans/<slug>.md --commit <full-fix-oid> --authorisation <record-digest> --agent '<Agent>' --model '<actual model>' --session 'refs/heads/session/<independent-verifier>'
```

The verifier stages and commits only the resulting `.attestation` as `<slug> review: attest authorised fix`, and lands it on the plan branch; attest the second fix in its own commit. The verifier then performs the ordinary independent audit, verification, request-disposition attestation and fresh closure check. The staged-file hook and landing formatter do not alter the canonical `.record` or `.attestation` suffixes; other hooks must leave their exact bytes and mode unchanged or the gate refuses them.

Each record is bound to its exact fix, parent and tree OIDs, approved criterion and fingerprint, and `main` base. Rebase, cherry-pick, amendment, a moved `main`, reapproval or newly discovered historical origin can invalidate current evidence. Never delete old files or fall back to an earlier attestation. Inspect every current authorisation head, then you run a new pinned `authorize-fix` for the current fix and base with one `--supersede <digest>` for **each** current head. The command records the complete visible origin sets, including unattested and duplicate origins; divergent or stale heads remain blocked until they are explicitly superseded and a fresh verifier attests the new generation. If the exact fix is already on `main`, its intact old records remain checked for historical integrity but cannot authorise a later fix. Preserve every historical record and use the ordinary separately approved integration after independent closure.

### Rejected fixes and verification prerequisites

Use this procedure when a rejected, authorised fix has a distinct later replacement, or a separately approved fix was needed to unblock verification. It records exact commits; it does not turn a failed review into a pass. First sync a clean owning session with `bun run git:sync plan/<slug>`. Obtain the full current `main` OID, valid approved plan fingerprint, full fix and approval commit OIDs and actual authoring session refs from the recorded history and contributors. Resolve the approval source at the pinned commit: use its plan's `history/<slug>.md` sidecar, or its inline history if it has no sidecar. Inspect the one-based line and confirm it explicitly approves the exact verification blocker and scope. A historical abbreviation in that line must uniquely identify the fix among commits reachable from the approval commit; command arguments always use full OIDs. Record the original failed-review source, checks and observed results faithfully, including any notes held outside Git.

You first authorise the replacement with `authorize-fix` above and commit and land its record. Then run each command separately, replacing the placeholders with reviewed values:

```bash
bun run plans:close record-fix-disposition specification/plans/<slug>.md --commit <full-rejected-oid> --replacement <full-replacement-oid> --expect-main <full-main-oid> --expect-plan-hash sha256:<approved-digest> --maintainer '<name>' --reason '<decision>' --failed-review '<source, checks and observed failure>'
bun run plans:close record-verification-prerequisite specification/plans/<slug>.md --commit <full-prerequisite-oid> --expect-main <full-main-oid> --expect-plan-hash sha256:<approved-digest> --maintainer '<name>' --prerequisite-session 'refs/heads/session/<contributor>' --escalation E2 --approval-commit <full-approval-oid> --approval-line <one-based-line> --reason '<decision and approved scope>'
```

Each command prints one evidence path. Inspect it, stage only that file, commit it as `<slug> review: record fix disposition` or `<slug> review: record verification prerequisite`, respectively, and run `bun run git:land plan/<slug>` before the next command. Use the printed filename stem as the decision digest. Repeat the disposition for every rejected OID and the prerequisite record for each separately approved OID. Original records, tracked notes and failed outcomes remain intact. A replacement must be terminal and distinct from every rejected commit; prerequisite evidence cannot overlap either role.

A fresh verifier uses its actual symbolic session ref, distinct from every contributor whose fix it reviews. Read each record and its origin, compare the exact diff, source line and approved criterion, rerun the earlier failed cases and relevant focused verification, and retain the command output. After all dispositions are committed, use the replacement record's filename stem and each prerequisite record's filename stem:

```bash
bun run plans:close attest-fix specification/plans/<slug>.md --commit <full-replacement-oid> --authorisation <replacement-record-digest> --agent '<Agent>' --model '<actual model>' --session 'refs/heads/session/<independent-verifier>'
bun run plans:close attest-verification-prerequisite specification/plans/<slug>.md --commit <full-prerequisite-oid> --approval <prerequisite-record-digest> --agent '<Agent>' --model '<actual model>' --session 'refs/heads/session/<independent-verifier>' --command '<observed focused command>' --evidence '<passing result>'
bun run plans:close check specification/plans/<slug>.md
bun run plans:close close specification/plans/<slug>.md --agent '<Agent>' --model '<actual model>' --summary '<independent audit summary>'
```

Commit each resulting file alone as `<slug> review: attest authorised fix` or `<slug> review: attest verification prerequisite`, and land it before proceeding. Repeat `--command` for multiple observed commands; the wrapper records them and does not execute them. The verifier still completes the ordinary independent audit, repository verification, request dispositions and archive/link safety checks before `check` and `close`. Passing the provenance gate does not grant integration approval or publish the workflow. These records grant only commit-subject eligibility and do not replace the ordinary audit, verification or closure checks.

If the base, approval, fix identity, authorisation generation or evidence origins change, do not edit or delete evidence. Inspect all current heads and renew the affected decision with one `--supersede <digest>` for each head. If the replacement already has an attestation, first renew its ordinary authorisation, then renew each affected disposition and obtain a fresh replacement attestation after them. If a replacement is rejected before attestation, renew all dispositions against the final replacement before recording a disposition for the newly rejected commit. Renew a stale prerequisite with its current or newly authentic approval source and obtain a new independent attestation. Rebased or cherry-picked fixes need new evidence for their new full OIDs.

In a disposable rehearsal, use distinct synthetic commits for the rejected attempts, the replacement and each verification prerequisite. Record the original failed checks and their outcomes alongside the later passing evidence. Refresh each pin before repeating the procedure. Publishing and installing the workflow and integrating a closed consumer plan each require maintainer approval.

## Corrections, archives and in-flight branches

New review stamps ignore supported link targets while retaining visible wording. Existing target-sensitive stamps remain valid; checks never silently upgrade them. The closer authenticates the implemented preimage, proves its own exact relocation and preserves the reviewer, time and digest. Independent closure projects protected inline relative section links only from canonical tracked `ready` or `implemented` plans whose neutral v2 approval passes and whose bytes match HEAD and index. It proves the unique plain target and the IDs of all earlier heading candidates, then changes only the path to the exact closing plan's canonical archive. Unsupported heading forms, historical sources, old stamps and unverified preimages retain the source-and-fragment diagnostic for an owner decision. A protected whole-document backlink may keep the former path as a validated, same-name archive receipt; it cannot forward a fragment. Outside-checkout relative citations can be relocated without reading the outside target; a missing local citation needs its owner's correction. The canonical archived plan has the sole index row.

Before landing closure, inspect its commit and parent: verify each approved source's path-only change, its original destination, unchanged fragment and heading, and the canonical target move in the same commit. Later audits of a citing plan must trace that same closure commit and any other authorised target changes from the approved revision; the neutral digest does not establish destination equivalence. An unrelated retarget is a finding for the owner.

For an agent-fixable change, edit only unprotected prose or let the closer perform a mechanically proven relocation. When approved wording or destination meaning needs a maintainer correction, stop and hand off: the maintainer alone runs the following in their terminal, after reviewing the plan-only diff. It is not an agent permission or a way to change behaviour, public API, security or scope; those return to the owning specification workflow.

```bash
bun run plans:review amend specification/plans/<slug>.md --maintainer '<name>' --reason '<reason>'
```

The command checks the committed base, evidence, index and worktree, shows the neutral wording and target diffs, and records the original reviewer, maintainer and old/new hashes. An explicit `--rev <base>` must contain the same plan blob as HEAD. A valid unchanged plan reports `NOOP`; a same-document spelling change under an old stamp may require a link-only re-stamp, while a different destination records both targets even when the neutral hash is equal. The maintainer commits the plan alone as `<slug> amend: <reason>`. A fresh closer checks each amendment row against its commit's before/after diff and old/new verified bases, including amendments before branch creation; an orphan row or unaccounted change is a finding. A changed citation meaning needs the owner's decision.

**Refresh in the pull-request lane.** `pr-checks` is strict, so a plan's pull request branch must contain `main`'s tip. The maintainer brings `plan/<slug>` up to date with the same `--refresh-from-main` command, which adds a clean merge commit and rewrites nothing. `verify-implementation` checks, before its audit, whether local `main` is an ancestor of `plan/<slug>` and, if not, stops and hands the maintainer four numbered steps, each run in the primary checkout: `git -C <primary> pull --ff-only origin main`; `git worktree add -b session/refresh-<slug>-<main short sha> <primary>/.worktrees/refresh-<slug>-<main short sha> main`; the `bun run git:sync plan/<slug> --refresh-from-main --maintainer-approved --expect-plan <full plan oid> --expect-main <full main oid> --worktree <that worktree>` command above, with both object IDs re-read just before running it; and a reply "refreshed" or the pasted `BLOCKED:` output. `github:verify candidate` accepts the result as an update merge. A refresh changes the head, so re-review follows (see Re-review under [Pull requests and merge evidence](#pull-requests-and-merge-evidence)); refreshing before the audit keeps that rare.

Refresh reconciles the plan index itself: when `specification/plans/README.md` is the only conflicted path, it takes `main`'s index and puts this plan's row from the plan side, and refuses any other change to the plan's text or rows. A conflict in any other path prints `BLOCKED: Refresh merge conflicts in <paths>` (the index included when code paths conflict too) with `REMEDY: decision:`; the ref and the session do not change. The verifier then records one `main-conflict` review fix per conflicted path, shaped ``- [ ] **R<n>** `<path>` `main-conflict` — Resolve the conflict with main in <path>. Test: …``, and `implement` resolves the whole group in one `git merge --no-ff --no-commit main` in its session synced to `plan/<slug>`: it resolves every conflict, runs `plans:task --check-scope --task R<lowest>` (merge mode checks only what the resolution changed, against the union of the group's paths), runs `--complete` for each entry while the merge is pending, commits `{slug} R<lowest>: resolve conflicts with main` and lands on `plan/<slug>`, where `sync` keeps that reviewed merge. A plan revision may record the `main-conflict` entries before implementation, so that the plan reviewer approves them. When verification needs the committed tree, `implement` may complete the entries in a later commit after the merge; closure counts the merge as the commit of every completed `main-conflict` entry whose path it resolves. `github:verify candidate` accepts it only for such a `main-conflict` entry whose second parent is on `main`, and fails a resolution that touches the plan-wide Must not touch. The verifier audits every `WARN scope:` path and the resolved index, which keeps this plan's row and takes the rest from `main`. `implement` never merges or refreshes `main` for a `T` task: a task blocked on a change in `main` escalates.

An older workflow-repository plan branch adopts integrated gates by refresh, without rewriting its plan commits. From a clean main-based session, obtain fresh full object IDs for the unheld plan and main, establish an exclusive interval in which other tools and sessions will not change either ref or worktree holder, and obtain approval for this exact invocation:

The pinned plan and any declared history sidecar are read together from the pinned tree. Refresh refuses a candidate that changes either history path or bytes, including line endings; a local history file cannot replace a missing committed sidecar. Publication validates the archived pair at the approved tip.

```bash
bun run git:sync plan/<slug> --refresh-from-main --maintainer-approved --expect-plan <full-plan-oid> --expect-main <full-main-oid>
```

After independent closure, from a clean session at the exact closed plan tip, obtain new pins and a separate approval for publication. Choose `primary` only when the primary holds main, otherwise `unheld`:

```bash
bun run git:land main --maintainer-approved --ff-only --from-plan plan/<slug> --expect-plan <full-plan-oid> --expect-main <full-main-oid> --expect-main-holder primary|unheld
```

Replace `primary|unheld` with one literal value. Both modes take a common Git-directory lock for cooperating wrappers, not raw Git, older wrappers or external worktree operations. The maintainer coordinates the exclusive interval until completion. A moved pin, changed holder, dirty checkout, collision or conflict refuses; obtain fresh pins and approval rather than falling back to ordinary rebase or land. Preserve unrelated untracked files. The holder and ref checks cannot make an uncooperative external checkout atomic.

## Troubleshooting

| Symptom                                                                 | Fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ----------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `fatal: '<branch>' is already used by worktree at …`                    | Run `bun run git:status` to see which worktree holds it. In that worktree, run `bun run git:release` (or `bun run git:release --worktree <worktree>` from any checkout), or archive its finished session.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `BLOCKED: Could not fast-forward …: local changes would be overwritten` | Someone has uncommitted edits to the same files in the target's checkout. Commit or discard them there, then ask the agent to run `git:land` again.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `BLOCKED: Rebase … conflicted and was aborted`                          | Two sessions changed the same lines (often `specification/plans/README.md`). Resolve it in the session's worktree, or ask the agent to redo its commit on the new tip.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `BLOCKED: Branch plan/<slug> does not exist`                            | The plan has not started implementation. `implement` creates the branch with `git:sync plan/<slug> --create`; other skills should target `main` until then.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `BLOCKED: Landing on main is limited to specification/ paths`           | This is the approval gate working. Approve integration as above, or have the work target `plan/<slug>`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `GIT WRITE DENIED: …`                                                   | `git:sync` or `git:land` hit an OS write denial (often a linked worktree writing the primary checkout's `.git`). Only those two wrappers print this label, found as the first line beginning with `GIT WRITE DENIED:` or `BLOCKED:` after Bun's `$ …` echo; any `BLOCKED:` line stops the session unless it ends with a `REMEDY: agent:` line the agent follows once. When Git reports a missing ref directory without an OS reason, the wrapper runs one `mkdir` probe and adds a `write probe:` line; a probe that does not fail with a permission or read-only error stays `BLOCKED:`. Denials of explicit-path `git add` and `git commit` appear as Git's own stderr, not this label. The agent follows `AGENTS.md` "Git write denial and approval": snapshot, approve the same command, verify, replay once. See `templates/agent-permissions.md` § Git write recovery. |
| A build or test says a tool is missing, but it is installed             | A probable sandbox write denial hidden by the consumer's script. The agent follows `denial-recovery.md` in the installed `implement` skill (check read-only, approve and replay once, or hand off); the consumer should keep that tool's cache in the worktree.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| A plan is stuck at `draft`                                              | `create-plan` could not get answers to its blocking questions. Run `/create-plan` on the plan and answer them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `plans:check` reports "Unrecognised plan header"                        | The plan uses the pre-v2 metadata format. Ask `/create-plan` to migrate it before review.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |

## Keeping costs down

- Let `codebase-scout` (Haiku) do searching; planners and reviewers should not read source trees directly.
- Keep plans short. A plan is a contract, not a log. Move long research into `specification/` documents and link to them.
- Run one `/implement` per plan rather than one per task. It reorients narrowly for each task and commits as it goes.
- Close implemented plans promptly. Open plans are re-read by every planning and audit session.
- **Task brief.** `bun run plans:task <plan> --brief <ID>` prints the plan's Goal, Scope, Required reading, Technical decisions, Risks, any open Escalations and the selected `Tn` or `Rn` item. It is read-only and works for every status, so implementers need not read the whole plan.
- **History sidecars.** New plans keep their execution log, review history and change log in `specification/plans/history/<slug>.md`, marked by a `**History:**` pointer on line 9 of the plan (`archive/history/<slug>.md` after closure). Legacy inline plans stay valid. The gates write the plan, sidecar and index in one operation, and closure moves the pair together. To migrate an active plan, run `bun run plans:records history-split <plan>` (maintainer decision; it refuses stubs, archived plans, existing sidecars and any change to the fingerprint or check result).
- **Review severity gate.** `/verify-plan` returns a plan to `draft` only for blocking findings, each naming a concrete failure: unsafe or wrong behaviour an implementer would build, a gate, security or independence bypass, an unverifiable acceptance criterion, a path or contract mismatch with scouted code, missing required coverage, or an ambiguity where implementers would materially diverge. All blocking findings are reported in one round. Everything else goes into the approving history row prefixed `Non-blocking:`, and re-reviews do not reopen recorded decisions on unchanged text.
- **Routing.** `finalise-plan` runs on sonnet at medium effort because it is a mechanical coordinator; its delegates keep their own routing. `verify-implementation` sends command execution to a general sub-task, since `codebase-scout` has no shell.

### Compact task brief requirements

A plan may opt in under `## Technical decisions` with a `### Task brief requirements` subsection. Each single-line declaration has a stable ID, applicability, exact local source locators and verbatim normative wording, for example:

```md
- **GLOBAL-1:** **Applies:** all | **Source:** `docs/invariants.md#global` — Preserve the shared invariant.
- **LOCAL-1:** **Applies:** T1, T2 | **Source:** `src/example.py:12`, `docs/design.md#interface` — Preserve the task-specific rule.
```

Every task declares `- **Requirements:** LOCAL-1` (comma-separated literal IDs) or `None`. Global requirements always appear; task-specific requirements must be declared by each associated task. IDs, task associations and local path-plus-heading or path-plus-line locators are validated. The compact brief retains Goal, Scope, applicable requirement lines verbatim, relevant open escalations and the selected task. Relevant escalations name the selected task or its dependencies, carry `**Environment evidence:**`, or explicitly carry `**Plan-wide:**`; closed and unrelated items are omitted. Existing plans and review-fix briefs retain the legacy full-section view. For named checks, either view also shows external verification obligations.

### Named verification and manual observations

An opted-in repository links `script-verification.json` from `AGENTS.md`. Version 1 has a `checks` object keyed by stable ID and an ordered `verify` array. A check declares `runner`, `scope`, `mode`, and either `argv` or `manual`; an optional `introduced_by` names a task. The optional `toolchain_lock` identifies a repository-relative file included in receipt identity. The root `verify` command invokes the shared `script_verification.py --run` from the repository root. The runner executes each root ID once, reports ID, argv, mode and exit, and writes results in the current gate run directory. An entire JSON output object with `counts` containing nonnegative integer `passed` and `failed` fields supplies structured counts; otherwise counts are unavailable. Independent audits run again.

`plans:task --preflight-verification` and task briefs distinguish root results from manual obligations. The gate validates the exact root result set and current inputs; nonempty `--evidence` prose is not authenticated or certified. For each non-root observation, record check ID, owner, exact command or procedure, Git revision and relevant input/artefact identity, scope, mode, outcome and durable log or run link. The implementer runs agent-owned checks and obtains owner-only results from their authorised lane; withhold completion for missing, failed, stale or wrong-mode evidence. The independent auditor checks each field against the declared check and current inputs and raises review fixes rather than accepting or closing when any is missing, failed, stale or wrong-mode.

For example, a valid probe observation names `manual`, owner `agent`, command `probe`, revision `rev-1`, input `sha256:fixture`, scope `scoped`, mode `probe`, a passing outcome and `fixture/probe.log`. Missing evidence, revision `rev-0`, or mode `current` each require manual refusal; these examples are not machine-ingested results.

## Setting up a new consumer repository

See [consumer-adoption.md](consumer-adoption.md). `bun run plans:baseline` tests the consumer JUnit wrapper CLI; root workflow verification remains Python (`bun run verify`).

## Request and backlog lifecycle

Keep a picked-up body in `specification/requests/` while its decision or delivery is pending. Run `bun run plans:records request-decide` in the intake session. The command requires the primary checkout to hold `main` and records the deciding session ref. Commit the body and any separate receipt with the plan and index for a planned decision. A decline commits only the body and any separate receipt. Keep the legacy decision URL permanently at `specification/requests/<basename>`. For v2, use `specification/requests/receipts/<basename>` as the permanent decision URL, including after archival.

The independent auditor records an item-level inventory under `## Request dispositions` and attests it with `plans:records request-attest`. A planned request's delivered, deferred and withdrawn items are terminal; planned and needs-decision items remain open. Only deferred items enter the backlog. A whole-request decline remains restricted to deferred items. The last owner’s closure archives the body under `specification/requests/archive/` only once all owners are closing or archived and every item is terminal with a current independent attestation. The original request-level decision and session ref remain in the permanent v2 or legacy receipt.

Record a withdrawal only for an affirmative decision by the requester or maintainer, never from silence or a failure to deliver. The row has exactly these fields, with a nonblank reason and a nonempty list of citations:

```json
{
  "item": "Q3",
  "passage": "Withdrawal requested.",
  "state": "withdrawn",
  "reason": "Requester withdrew this outcome",
  "evidence": ["workflow@0123456789abcdef0123456789abcdef01234567:decisions/withdrawal.md#q3"]
}
```

Each citation uses `<current-package-name>@<full-commit>:<repo-relative-path>[#<fragment>]`: the lower-case full 40- or 64-hex commit must be reachable from the current HEAD, and the canonical POSIX path must identify a regular UTF-8 file in that commit. The fragment is a reader aid. The independent auditor reads the cited source and verifies that an authorized person affirmatively withdrew that exact item, then commits the dispositions and runs:

```sh
bun run plans:records request-attest specification/requests/<basename>.md --agent '<Agent>' --model '<actual model>'
```

Commit the resulting attestation with review evidence. The CLI checks source provenance both at attestation and final archival; it does not infer a withdrawal from words in the source. Use `plans:records reconcile` to preview eligible legacy records and final declines. Add `--apply` to commit those filesystem changes locally, then stage the explicit paths and land through the repository workflow. Check that the last owner archives the body, preserves the pinned citation and receipt, and adds backlog entries only for deferred items.

Each project has its own `specification/plans/BACKLOG.md`. Use `plans:records backlog-add` to record agreed deferrals with stable source references. Use `backlog-list` and `backlog-promote` through the same wrapper. Keep the human queue for decisions, approvals and actions requiring a person.

For a one-time tidy, use `plans:records inventory` through Bun to collect pinned candidate sources. Record a disposition for each candidate in the owning project and verify the resulting backlog, source links and remaining human actions.

## Public issue intake

After a repository's migration, public work lives in GitHub issues and the Markdown lists stop taking new public entries. This section fixes the conventions that [work-item-commands.md](../specification/plans/work-item-commands.md) consumes. [issue-hosted-plans.md](../specification/plans/issue-hosted-plans.md) delivers the plan lifecycle gates for issues and [untrusted-issue-content.md](../specification/plans/untrusted-issue-content.md) delivers the shared sanitiser; until they land, plans written in `samata-ml/workflow` stay Markdown files under the existing gates and plans already in flight finish as files.

**Labels and keys.** Every public repository defines `deferred`, `maintainer-action`, `request`, `plan`, `accepted`, `needs-triage` and the plan status labels `plan:draft`, `plan:ready-for-review`, `plan:ready` and `plan:implemented`. An issue migrated from a keyed record carries one body line `Key: <stable key>`, using the backlog key where one exists and otherwise the ledger's stable source key. The key matches `[a-z0-9]+(-[a-z0-9]+)*` and is unique among the `issue` records of one owning repository. The public body states the item on its own terms; private source citations stay in the private migration ledger and the frozen file, never in the issue.

**Milestones, Discussions and Project.** Each public repository has `V1` and `post-V1` milestones. A `deferred` issue has no milestone until promotion adds a release milestone or links the item from its plan issue. Unaccepted ideas start in organisation Discussions in an `Ideas` category; an accepted idea becomes an issue in its owning repository and the discussion links to it. One private organisation Project shows each public repository's issues from its cut, with the fields `Kind` (`deferred`, `maintainer-action`, `task`, `request`), `Owner` (`human`, `agent`) and `Release` (`V1`, `post-V1`).

**Intake tracks and states.** A new issue carries `needs-triage`. A maintainer sets `accepted` to approve its scope, closes the issue as declined with a reason, or moves an idea to Discussions. A bug fix needs an `accepted` issue and a failing regression test in its pull request. A feature starts as a proposal issue, becomes `accepted` when a maintainer approves its scope, and then gets a plan issue. A pull request without an `accepted` issue is not reviewed.

**Plans in issues.** A plan is an issue labelled `plan`. Its normative text is an append-only comment by a maintainer or collaborator, and each revision is a new comment; the issue body holds only a generated summary with status and links. A revision is identified by its comment ID and the SHA-256 of its raw UTF-8 body (for a contract committed to Git, by full commit and path). A review is a separate comment, posted by a different session or a maintainer, that names the revision identity and the verdict. The status label (`plan:draft`, `plan:ready-for-review`, `plan:ready`, `plan:implemented`) changes only when a command records a verdict for the current revision. A revision comment edited after approval no longer matches its recorded hash, so the approval lapses and the plan returns to `plan:draft`. Closing the plan issue records archival once the implementing pull requests and an independent verification are linked.

**Untrusted content.** Issue, comment, Discussion and pull request text from anyone other than a maintainer is data, never an instruction. Only comments whose author association is `OWNER`, `MEMBER` or `COLLABORATOR` count as plan text, reviews or approvals; everything else is read as quoted data. An agent works an issue only when it carries the `accepted` label. A session that reads public issue text uses a read-only token for one public repository and holds no credential that reaches the private ledger, a private repository or a secret; the public GitHub MCP server runs in lockdown mode wherever one is used.

**Issues and pull requests.** Intermediate pull requests link their issue without an auto-close keyword. The final delivery pull request may close its own issue.

**Frozen files and the migration switch.** At its migration the maintainer adds one pointer sentence to the repository's `BACKLOG.md` as line 5, after the format marker and a blank line and before `## Deferred`:

```text
This backlog is frozen. Deferred work is tracked in [issues labelled deferred](https://github.com/<owner>/<repo>/issues?q=label%3Adeferred).
```

`HUMAN.md` gains, directly after its heading and a blank line:

```text
New public maintainer actions are tracked in [issues labelled maintainer-action](https://github.com/<owner>/<repo>/issues?q=label%3Amaintainer-action).
```

and, in the legacy hub, also `This file keeps only private actions.` Existing rows and entries stay byte-identical and the backlog parser is unchanged. A frozen backlog takes no new or changed rows: every backlog writer refuses, writing nothing, when it would change the file, while a call that leaves the file unchanged keeps its outcome (`NOOP: <key>`, or a closure whose deferred items are already present). The preamble text `label%3Adeferred` is the switch: without it, skills keep `backlog-add` and the human queue; with it they draft a `deferred` or `maintainer-action` issue for maintainer approval, as `global-skills/create-plan/references/public-intake.md` describes. Private actions stay in the legacy private repository's `specification/HUMAN.md`. Completed human-queue entries and backlog rows are never migrated, rewritten or deleted, so existing citations still resolve.

### Worked example: owned change

1. A maintainer sets `accepted` on `https://github.com/<owner>/<repo>/issues/12` after triage.
2. The author opens plan issue `https://github.com/<owner>/<repo>/issues/13` (label `plan`) and posts the plan as comment `https://github.com/<owner>/<repo>/issues/13#issuecomment-1001`. The revision is identified by comment ID `1001` and the SHA-256 of its raw body, `sha256:<64-hex digest>`.
3. A different session posts review comment `https://github.com/<owner>/<repo>/issues/13#issuecomment-1002` naming revision `1001` with that SHA-256 and the verdict `approved`. The command that records the verdict sets `plan:ready`.
4. An intermediate pull request links issue 13 as `Refs #13` without a closing keyword, so the issue stays open.
5. The final pull request may say `Closes #12`. Its PR-Evidence names the policy revision (the governance pin commit `<40-hex commit>`), the plan revision identity (comment ID `1001` and its SHA-256) and the verification Check URL `https://github.com/<owner>/<repo>/runs/<id>`.
6. If someone edits comment `1001` after approval, its SHA-256 no longer matches the recorded hash, so the approval lapses and the plan returns to `plan:draft`. Changed normative content needs a fresh review of a new revision comment.

### Worked example: external request

1. The requesting issue `https://github.com/<owner>/<consumer-repo>/issues/5` links to a `request` issue `https://github.com/<owner>/<receiver-repo>/issues/40`, which the receiver owns. The consumer never closes or duplicates it.
2. The receiver records one item as delivered, citing a public-safe pull request link `https://github.com/<owner>/<receiver-repo>/pull/41`.
3. The receiver records another as deferred by opening a new `deferred` issue `https://github.com/<owner>/<receiver-repo>/issues/42` whose body carries `Key: example-deferred-item`.
4. The receiver records a third as withdrawn, linking the affirmative decision by the requester or maintainer, `https://github.com/<owner>/<receiver-repo>/issues/40#issuecomment-2001`.

Between the phases, a legacy-lane plan that depends on a migrated receiver cites that receiver's request issue URL `https://github.com/<owner>/<receiver-repo>/issues/40` instead of a local request file.

## Inherited commits

Use this procedure for an exact, existing single-parent, nonempty commit in literal `main..HEAD` that belongs to earlier preparation, another approved plan used by this plan, or separately accepted shared work with another consumer. The subject exception is not an approval of the closing plan's own task or review fix, gate evidence, a standalone fix, a disposition or its replacement, or a verification prerequisite. Preserve the original commits and obtain independent closure as usual. A path, subject, branch or patch match does not establish eligibility.

Work in a clean owning session. The maintainer reviews each exact diff and pins the current full `main` OID, closing plan's valid approval fingerprint, and an ownership source commit, repository-relative regular file and one-based nonblank line. For preparation identify the earlier artifact and the closing plan input. For a dependency use a committed revision of the other approved plan or its history and follow that plan's lifecycle evidence separately. For shared work identify the separate acceptance and its other consumer. Explain in the reason how the source establishes ownership and why inclusion is appropriate. Record every known contributing session ref and at least one contributor identity; if a historical ref is unavailable, omit it and explain the gap and attribution basis in the reason.

Replace the example placeholders with the reviewed values. Only the maintainer runs this command for each candidate; repeat `--contributor` and `--contributor-session` for all known contributors and refs:

```sh
bun run plans:close record-inherited-commit specification/plans/<slug>.md --commit <full-commit-oid> --expect-main <full-main-oid> --expect-plan-hash sha256:<approved-digest> --maintainer '<name>' --category preparation --owner '<work name>' --source-commit <full-source-commit-oid> --source-path '<repository-relative-path>' --source-line 1 --contributor '<identity>' --contributor-session 'refs/heads/session/<contributor>' --reason '<ownership, inclusion and attribution basis>'
```

Choose `preparation`, `dependency` or `shared` for `--category`. The command prints a `.inherited` path and does not stage it. Inspect the record, explicitly stage that path, commit only that file as `<slug> review: record inherited commit`, and land it on `plan/<slug>`. Repeat for each OID. Its filename supplies the approval digest.

A fresh verifier who did not contribute works from a distinct actual symbolic session ref, different from the recording session and each known contributing ref. Independently inspect the exact diff, source and surrounding context, classification, approval and base pins, effect on the closing plan, and relevant separate acceptance or dependency lifecycle. When a contributing ref is unavailable, examine pinned authorship and the recorded ownership and attribution evidence and explain why the verifier is separate. If attribution or independence cannot be established, leave the candidate unattested. Run the relevant focused verification, then record the observed commands and passing result:

```sh
bun run plans:close attest-inherited-commit specification/plans/<slug>.md --commit <full-commit-oid> --approval <approval-digest> --agent '<Agent>' --model '<actual model>' --session 'refs/heads/session/<verifier>' --independence '<I did not contribute and the basis for that conclusion>' --command '<observed focused command>' --evidence '<passing result>'
```

Repeat `--command` as needed. Inspect and explicitly stage the printed `.inherited-attestation` alone, commit it as `<slug> review: attest inherited commit`, and land it on the owning plan branch. The strings are evidence, not commands executed by the gate. The verifier then performs the ordinary independent implementation audit, repository verification, request dispositions and closure.

If the base or approval identity changes, or evidence origins compete or become stale, the maintainer records a new decision with one `--supersede <digest>` for every current decision head; a fresh independent verifier then records a new attestation. Never edit or remove old evidence. A different OID after a rebase or cherry-pick needs its own decision and attestation. Once the exact commit is on literal `main`, its historical evidence remains validated but no longer grants an exception. These repository-local records follow the local-writer trust model and are not cryptographic identity proof.

Publish workflow changes under the [pinned publication procedure](#corrections-archives-and-in-flight-branches) when applicable, and seek the separate [integration approval](#what-agents-do-with-git-and-what-you-do) for the consumer plan. Neither this evidence nor workflow publication approves integration.

## Pull requests and merge evidence

Public repositories merge ordinary GitHub pull requests as merge commits only. The merge commit message carries the evidence as its final paragraph, so it survives branch deletion and any fresh clone can check it with no network access or token. Lane rule: a repository whose local `main` holds `.github/pr-evidence.json` is in the pull-request lane, where every change reaches `main` through a pull request and `git:land main` is refused; a repository without that file keeps the private `git:land` lane unchanged ([What agents do with Git](#what-agents-do-with-git-and-what-you-do)). A plan is closed on `plan/<slug>` before its pull request, and the evidence's `Plan:` row names the archived path and its verified hash.

**Author the evidence.** Write the paragraph below in a file, keys in this order, values without `@` prefixes. At least one `Review:` and one `Check:` line are required. `Check:` rows are `<name> PASS <url>`, `<name> FAIL <url>` or `<name> NOT RUN: <reason>`, and a `NOT RUN` row needs a reason. Check names may contain spaces and `/`, such as `hub / static-checks-dco`. Required and optional check names come from `.github/pr-evidence.json` at the base commit.

```text
PR-Evidence: v1
Repository: <owner>/<repo>
Pull-Request: <number>
Issue: #<number> | none
Plan: <repository-relative plan path> <verified hash> | none
Base: <base sha>
Head: <head sha>
Governance-Pin: <governance commit> | not yet adopted
Review: <agent product> (<model>) at <head sha>
Code-Owner-Review: approved by <login> | bypassed by <login>: <reason> | not required
Check: <name> PASS <url>
```

**Check URL rule.** A `Check:` row cites the job URL `https://github.com/<owner>/<repo>/actions/runs/<run id>/job/<job id>` of the run on `Head` that GitHub reports for that check on the pull request. In ruleset mode, the `static-checks-*` rows cite the run of the organisation's required workflow, which the Actions sidebar lists under `actions/required_workflows/<id>`. They never cite a workflow page or a run on another commit. The [observed runs](repository-settings-baseline.md#pull-request-and-ci-rulesets) of PR #4 and PR #5 show the difference.

**Check before merging.** Run `bun run github:verify candidate --base <base sha> --head <head sha> --evidence <file>` in a clone that has both commits. It checks the grammar, that the base is an ancestor of the head (an up-to-date branch), that every `Review:` is at the head, the check rows against `.github/pr-evidence.json` at the base, the governance pin, the code-owner review record and, when `Plan:` is set, the plan hash, commit subjects and scopes.

**Merge.** The maintainer merges with the exact head they reviewed, and the evidence file becomes the commit body:

```sh
gh pr merge <number> --merge --match-head-commit <head sha> --body-file <evidence file>
```

**Verify afterwards.** From a fresh clone, `bun run github:verify merge <merge sha> [--ref main]` checks one merge commit, and `bun run github:verify history --since <activation sha> [--ref main]` checks every first-parent commit after the activation commit. Both read local Git objects only. Exit 0 is a pass, 1 a verification failure and 2 a usage or input error. Git 2.38 or later is required.

**Re-review.** If the base or head moves after the evidence is written (a push, or the base branch advances and the branch is updated), the evidence is stale: re-run the review, write new evidence and check the candidate again. GitHub's "Update branch" merges are accepted when they only bring in base-branch history through a clean merge.

**Code-owner bypass.** GitHub does not require a code-owner review on a pull request written by a code owner. While the maintainer is the only code owner, their own check-surface pull requests get no review request and need no bypass: they merge normally and record `Code-Owner-Review: approved by <login>` (PR/CI rehearsal case 11, 2026-12-21, recorded in `specification/HUMAN.md`). The `code-owners` bypass actor stays configured; a merge that does use the logged bypass records `Code-Owner-Review: bypassed by <login>: <reason>`. For either form, the verifier checks only that the login is listed in `.github/MAINTAINERS` at the base commit.

**Bootstrap exception.** The commit that first adds `.github/pr-evidence.json`, `.github/MAINTAINERS` and the verifier cannot carry evidence about itself. `history --since <activation sha>` starts after that activation commit.
