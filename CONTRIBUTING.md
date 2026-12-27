# Contributing to samata-ml/workflow

## Reporting and proposing

Use the Issues tab to report a bug or propose a change. A bug report states the release tag or commit you used and enough detail to reproduce it. A feature proposal states the outcome you want, its scope and the alternatives you considered. Keep credentials and private records out of public reports. Report a vulnerability through [SECURITY.md](SECURITY.md), not an issue. Raise an idea that is not yet a proposal in the organisation Discussions, in the Ideas category.

A maintainer labels an issue `accepted` when its scope is approved. No pull request is reviewed without an `accepted` issue. A bug fix pull request also includes a failing regression test that the fix makes pass.

## Working from a fork

Fork the repository, make a branch and open a pull request against the default branch. [FORKS.md](FORKS.md) sets out the terms for forks.

Run `bun run verify` before you open the pull request. The [Dev Container guide](docs/dev-containers.md) sets up a standalone clone with every tool it needs; read its note on credentials before you open code from a fork you do not trust.

## Licence and contribution terms

The project's original work is distributed under the Apache License 2.0 (see [LICENSE](LICENSE)). Contributions are covered by the submission terms in Section 5 of that licence. The DCO sign-off additionally certifies that you have the right to submit the contribution. Retain applicable attribution and identify any third-party material and its terms when proposing a change. The [third-party inventory](THIRD_PARTY_NOTICES.md) records the release's dependency and redistribution scope.

## Developer Certificate of Origin

Every commit is signed off under the [Developer Certificate of Origin 1.1](https://developercertificate.org/). When the governance repository releases its AI policy, which carries the DCO wording, the pinned release of that policy replaces this link. Sign off with `git commit -s`. The trailer must read exactly `Signed-off-by: <author name> <<author email>>` and match the commit author.

Agents never add the trailer. If you used an agent, review its commits yourself, then sign them off with `git rebase --signoff <base>` before you open the pull request. A pull request opened by a listed maintainer is exempt only for commits authored with a listed maintainer email.

## AI assistance

AI assistance is allowed. The human contributor is accountable for every line submitted. Disclose substantial assistance in the pull request, together with the evidence that verified the result. Agents never sign off.

## Pull requests

Fill in the pull request template: the owning issue, the evidence block with one row per required check, the DCO statement and the AI-assistance disclosure.

## Credit

Contributors are credited by GitHub login in the release notes of the release that ships their change.

## Code of conduct

Take part under the [Code of Conduct](CODE_OF_CONDUCT.md).

## Working with the workflow

Read [docs/WORKFLOW.md](docs/WORKFLOW.md) for the human guide to planning, reviewing, implementing and closing work. The binding rules for agents are in [AGENTS.md](AGENTS.md#git-workflow).

In short:

- Every session works in its own worktree and commits on its own session branch, staging explicit paths only.
- `bun run git:sync <target>` at the start and `bun run git:land <target>` at the end move work onto `main` (specification only) or `plan/<slug>` (everything for an approved plan). Nobody checks out a shared branch in a session worktree.
- Integrating a plan branch or other code into `main` needs maintainer approval; the maintainer can run the land for a session from the primary checkout with `--worktree <session>`. Never push or add remotes.

Agent sessions for this repository take their skills from this clone through the [isolated session profile](docs/isolated-session-profile.md), never from skill links in a home directory. Land skill changes only after `bun run verify` passes.
