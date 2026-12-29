# Retiring the legacy host setup

This procedure retires the manual host setup from the contributor lane without breaking plans that still depend on it. It changes and deletes nothing by itself. [V1 workflow bundle publication](../specification/plans/archive/v1-workflow-bundle-publication.md) applies the rollout here and [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md) applies it in each sibling. Each of them records its own fresh-clone and rollback evidence before it retires any active instruction.

## Lanes

- **Contributor lane (current):** a standalone clone in the [Dev Container](dev-containers.md). No manual hook step, host formatter, profile or home skill link or linked worktree is needed to verify or contribute.
- **Native lane (legacy, explicit):** host tools, as in [without a container](dev-containers.md#without-a-container). It stays supported.
- **Private lane (legacy, pinned):** in-flight private plans keep their existing refs, wrappers, hook settings, linked worktrees and protected paths until they close.

## Inventory

Taken at revision `2b888cdb5a5ca36897b664e32bc03380dd96d8eb`. Take it again at the revision being cut.

| Legacy item                                                    | Where it is defined at that revision                                                                                                                       | Replacement or disposition                                                                                                                                                                                             |
| -------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Manual `git config core.hooksPath .githooks`                   | [consumer adoption](consumer-adoption.md) formatting step 3; the hook in `.githooks/pre-commit`                                                            | `scripts/dev/post-create` sets it in each contributor clone. Native and private lanes keep the manual step.                                                                                                            |
| Blame-ignore setting in the same step                          | [consumer adoption](consumer-adoption.md) formatting step 3                                                                                                | This repository tracks no blame-ignore file, so nothing replaces it here. A consumer that has one keeps the step.                                                                                                      |
| Host `dprint`, Ruff and Prettier installs                      | [consumer adoption](consumer-adoption.md) formatting introduction; [without a container](dev-containers.md#without-a-container)                            | The locked base provides `dprint` and Ruff, and `npm ci` provides Prettier. Native and private lanes keep the host installs.                                                                                           |
| Skill links from the isolated session profile                  | `scripts/dev/profile-skills.py`; [isolated session profile](isolated-session-profile.md)                                                                   | Workspace-local install owned by [V1 workflow bundle publication](../specification/plans/archive/v1-workflow-bundle-publication.md). Retained for agent sessions until that is published.                              |
| `$HOME/.agents/skills` registrations in `package.json` scripts | [consumer adoption](consumer-adoption.md) formatting step 2; `global-skills/create-plan/assets/handoff-prompt.md`                                          | Same workspace-local install. Retained in consumers until [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md) applies it.                                                                                     |
| Legacy hub home links made by its bootstrap script             | [isolated session profile](isolated-session-profile.md) § When to use it (the script is not in this repository)                                            | Stays with the legacy private hub. Never load them in a session on a new-hub clone.                                                                                                                                    |
| Linked-worktree session commands                               | `AGENTS.md` § Git workflow; [workflow guide](WORKFLOW.md); `CONTRIBUTING.md`; `package.json` `git:*` scripts                                               | Contributors use an ordinary clone. Agent lifecycle work keeps linked worktrees; this procedure does not change it.                                                                                                    |
| Worktree and symlink shims                                     | None in this repository. `CLAUDE.md` is a symlink to `AGENTS.md`                                                                                           | Nothing to retire.                                                                                                                                                                                                     |
| Git-directory state                                            | `global-skills/implement/scripts/git_land.py`: the `agent-workflow-*` markers, plan, logs and lock in Git directories; `.agent-workflow/` in each worktree | Kept in the private and lifecycle lanes. Never delete it while a plan is open: it records scope, completion and integration.                                                                                           |
| Protected citations                                            | `specification/plans/archive/`, its `history/` sidecars, request receipts and the links they make into `docs/`                                             | Preserved at their paths and recorded revisions. Keep the cited headings, such as the [workflow guide](WORKFLOW.md) sections on the request and backlog lifecycle and on corrections, archives and in-flight branches. |

To repeat the inventory, search the revision being cut:

```sh
git grep -nE '\.agents/skills|core\.hooksPath|git worktree|profile-skills|bootstrap' <revision>
git grep -noE '\]\([^)]*docs/[^)]*\)' <revision> -- specification/plans/archive
```

Do not edit [consumer adoption](consumer-adoption.md) or the [isolated session profile](isolated-session-profile.md) as part of the cut. Link them as explicit legacy routes: native installation in the former, sign-in and skill links in the latter, and Git recovery in the [workflow guide](WORKFLOW.md). The plans that own their replacements reword them.

## Private ledger

The maintainer keeps the ledger in the private legacy checkout, never in a public repository or on a hosted runner. It has one row for each in-flight plan or request and each sibling (`governance`, `web-ml`, `app`, `datasets`), and lists the protected documents:

```json
{
	"format": 1,
	"records": [
		{
			"kind": "plan",
			"name": "<slug>",
			"revision": "<full commit of the pinned checkout>",
			"entryPoints": ["bun run plans:check"],
			"disposition": "retain",
			"decision": "<the approved successor or retention decision>",
			"evidence": "<where the validation is recorded>"
		}
	],
	"protected": [{ "path": "specification/plans/archive/<slug>.md", "sha256": "<of the file>" }]
}
```

`kind` is `plan`, `request` or `sibling`; `disposition` is `successor` or `retain`. Check it against the pinned checkout:

```sh
python3 -I -B templates/devcontainer/fixtures/legacy.py check --ledger <ledger.json> --checkout <pinned checkout>
```

Each `HOLD` line names the record or document: a row with no revision, entry point, evidence, disposition or decision; a missing sibling; or a protected document that is missing, has different bytes, or has a broken link or heading anchor. **Any hold stops the cutover.** The check reads files only.

## Cutover

1. Confirm that no `HOLD` remains and record the reviewed revision.
2. Verify both paths: `bun run verify` in the Dev Container from a fresh clone, and the pinned private lane's own `bun run verify`, `bun run plans:check` and `bun run git:status`.
3. Put the configuration change and the pins it was tested with in one commit, so that one revert restores both.
4. Verify both paths again, then announce the contributor lane. Keep the native lane labelled as legacy.

Removing or altering a live legacy file is a separate change. It needs approval once the inventory shows that no user and no protected link remains. Do not delete worktrees, Git metadata, credentials or evidence as part of this procedure.

## Rollback

1. Revert the cutover commit. Configuration, image, bundle and source pins go back together; see [change or restore a pin](dev-containers.md#change-or-restore-a-pin).
2. Recreate the contributor container with `--remove-existing-container`, or **Dev Containers: Rebuild Container**.
3. Verify both paths again and compare contributor commits and evidence refs with their recorded IDs.

Contributor commits stay in the clone. Desktop SSH host-key and account-state volumes are not touched by a rebuild or by `scripts/dev/desktop down`; keep them, so that host identity does not change. Do not remove Docker volumes as part of a rollback.

## Rehearsal

The rehearsal runs on an arm64 Mac with Docker Desktop. It needs git, Bun, Python 3.11 or newer, Node with npm, the hook's `dprint` and Ruff, and access to the npm registry, and it makes no architecture claim. It works only in disposable clones with synthetic plans and a synthetic ledger, so it reads no private data. Start from a standalone clone that no other session is using, at the reviewed revision:

```sh
git clone --no-local <checkout> <new directory>/original
git -C <new directory>/original checkout --detach <reviewed revision>
python3 -I -B <new directory>/original/templates/devcontainer/fixtures/legacy.py rehearse \
  --source <new directory>/original --work <new directory>/rehearsal
```

It prints a `workflow-legacy-rehearsal v1` block, also saved as `evidence.txt` beside the full `rehearsal.log` in the work directory. It runs `bun run verify` four times, so allow for that.

In one clone it opens the contributor container with an empty Docker configuration and no agent or Git identity, confirms the ordinary clone, the hook setting from `post-create`, the image's formatters and the absence of skill links, and verifies. In a second, pinned clone with the legacy `npm ci`, a linked worktree and the manual hook step it verifies a synthetic approved plan, an archived citation and the `plans:check` and `git:status` wrappers. It observes a hold for a broken protected link and another for a missing disposition, applies and reverts the fixture cutover, verifies both paths again, and checks that contributor commits, evidence refs and worktree registrations are unchanged. It removes only its own container.
