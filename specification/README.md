# Specification index

The [implementation plan index](plans/README.md) lists the plans that carry this repository's V1 work. Plans before the issue-based workflow lands are Markdown files under the existing gates.

The repository's [workflow guide](../docs/WORKFLOW.md) describes the lifecycle. The [shared script standards](../docs/script-standards.md) describe requirements for script changes. The test suite creates disposable plans and requests to exercise approval, implementation and closure.

The shared community files (contribution, security and conduct guidance, fork terms, a pull request template and issue forms) are templates in [templates/community/](../templates/community/). The hub adopts them as its [CONTRIBUTING.md](../CONTRIBUTING.md) and the files beside it.

Pull request and merge-evidence rules are in the [pull requests and merge evidence](../docs/WORKFLOW.md#pull-requests-and-merge-evidence) section of the workflow guide.

The [Dev Container guide](../docs/dev-containers.md) is the contributor entry point: a standalone clone opened in the container verifies with `bun run verify`. Existing plans keep the current lifecycle (linked worktrees, the plan gates and the isolated session profile).

The [legacy setup retirement procedure](../docs/devcontainer-retirement.md) covers removing the manual host setup from the contributor lane. It names the evidence that protects existing plans during the public cut: a private ledger with no hold, protected citations that still resolve, and verification of both the contributor lane and the pinned private lane before and after a rollback.

## Published artefacts and adoption

The published bundle, its release manifest and the pins an adopter records are described in [workflow bundle release](../docs/workflow-release.md). An adopting repository installs a reviewed revision into its own clone with the [clone-local workflow install](../docs/consumer-adoption.md#clone-local-workflow-install).

## Work entry points

**Public work** enters through GitHub issues. Each public repository takes new deferred work as an issue labelled `deferred`, public maintainer actions as issues labelled `maintainer-action`, and requests from other repositories as `request` issues owned by the receiver. Unaccepted ideas start in organisation Discussions, and one private organisation Project shows the queue. An issue is worked only once a maintainer labels it `accepted`. The conventions are in [Public issue intake](../docs/WORKFLOW.md#public-issue-intake), and per-repository adoption steps are in the [consumer adoption guide](../docs/consumer-adoption.md).

**Private work** stays in the legacy private lane: its plans, receipts and `specification/HUMAN.md`, which keeps only private actions after the cut. Private actions never move into a public repository.

**After a repository's migration**, its `BACKLOG.md` is frozen and points to the label search, and its `HUMAN.md` takes no new public entries. Existing rows and entries stay in place so their citations still resolve. Until then, `plans:records backlog-add` and the human queue work as before.

The per-repository checklist for moving to issue intake, with the ledger checker and its synthetic fixture, is in the [public issue intake adoption](../docs/consumer-adoption.md#public-issue-intake-adoption) section of the consumer adoption guide.
