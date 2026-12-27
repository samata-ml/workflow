# workflow

Shared agent workflow tooling for the `samata-ml` projects. It provides lifecycle skills, gate scripts, a read-only search subagent and `AGENTS.md` templates for Claude Code, Google Antigravity and OpenAI Codex.

This repository is the public home of the workflow. Its first commit is a reviewed root of the earlier private hub, without that hub's history. The earlier dissertation release stays in the [personal repository](https://github.com/alexduncan/agent-workflow) under the `dissertation-artefact-v1` tag, which remains the citation target for that work.

## Using the workflow

**Start here:** [docs/WORKFLOW.md](docs/WORKFLOW.md) explains how to plan, review, implement and close changes.

The [specification index](specification/README.md) links the plans that carry the V1 work. The [shared script standards](docs/script-standards.md) apply to script changes.

## Agent sessions

Sessions for this repository take their skills from this clone, never from skill links in your own home directory. Follow the [isolated session profile](docs/isolated-session-profile.md) to start one with an empty home.

## Verification

The quickest start needs only Git and Docker: fork or clone, open the folder in the Dev Container (VS Code with the Dev Containers extension, or `npx --yes @devcontainers/cli@0.89.0 up --workspace-folder .`, which needs Node), then run `bun run verify`. The [Dev Container guide](docs/dev-containers.md) covers trust, credentials and troubleshooting.

Without a container, install Bun and Python 3.10 or later, run `npm ci`, then `bun run verify`.

## Repository settings

Every `samata-ml` repository passes the [settings baseline](docs/repository-settings-baseline.md).

## Contributing and licence

Read [CONTRIBUTING.md](CONTRIBUTING.md), the [security policy](SECURITY.md) and the [code of conduct](CODE_OF_CONDUCT.md). The project is distributed under the [Apache License 2.0](LICENSE).
