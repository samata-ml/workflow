# Contributing

Use the Issues tab of the public GitHub repository to report a bug, request a change or discuss a contribution. Include the release tag or commit you used and enough information to reproduce the issue. Keep credentials and private workflow records out of public reports.

The project's original work is distributed under the [Apache License 2.0](LICENSE). Contributions are covered by the submission terms in Section 5. Retain applicable attribution and identify any third-party material and its terms when proposing a change. The [third-party inventory](THIRD_PARTY_NOTICES.md) records the release's dependency and redistribution scope.

Read [docs/WORKFLOW.md](docs/WORKFLOW.md) for the human guide to planning, reviewing, implementing and closing work. The binding rules for agents are in [AGENTS.md](AGENTS.md#git-workflow).

In short:

- Every session works in its own worktree and commits on its own session branch, staging explicit paths only.
- `bun run git:sync <target>` at the start and `bun run git:land <target>` at the end move work onto `main` (specification only) or `plan/<slug>` (everything for an approved plan). Nobody checks out a shared branch in a session worktree.
- Integrating a plan branch or other code into `main` needs maintainer approval; the maintainer can run the land for a session from the primary checkout with `--worktree <session>`. Never push or add remotes.

Agent sessions for this repository take their skills from this clone through the [isolated session profile](docs/isolated-session-profile.md), never from skill links in a home directory. Land skill changes only after `bun run verify` passes.
