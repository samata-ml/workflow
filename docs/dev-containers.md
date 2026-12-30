# Dev Container for contributors

The repository ships a Dev Container, so you can verify a change without installing Python, Bun, dprint or Ruff on your machine. The editor route needs only Git, Docker and the editor; the command line route also needs Node. It needs no sibling checkout, agent account, private registry or credential. The image is built on your machine from [devcontainer/base/](../devcontainer/base/) and uses only public downloads over HTTPS.

## Before you open fork code

Opening a Dev Container runs code from the checked-out revision: the image build, then `scripts/dev/post-create`. Read the diff first, or use the credential-free route below.

An editor can share your Git credentials and SSH agent with the container. The repository configuration cannot prevent that. In VS Code you can recognise it inside the container: `echo "$SSH_AUTH_SOCK"` prints a path, `git config --show-origin --get-all credential.helper` names a helper, or `git config --global user.email` shows your own address. For a fork you do not trust, use a clean client environment with its own Git configuration, no SSH agent or credential helper, no provider keys in the environment, and no dotfiles or account integrations. See [sharing Git credentials](https://code.visualstudio.com/remote/advancedcontainers/sharing-git-credentials).

A path in `SSH_AUTH_SOCK` means your agent is forwarded even when it holds no key: a key you add later can be used from the container. VS Code forwards the agent whenever its own environment has a non-empty `SSH_AUTH_SOCK`, and on macOS the system sets one for every application. To turn forwarding off, quit VS Code completely, then start it from a terminal with the variable set to empty:

```sh
SSH_AUTH_SOCK= code .
```

Reopen in the container and run `echo "$SSH_AUTH_SOCK"` again. If it still prints a path, use the credential-free route below. Forwarding of Git configuration and credentials is separate: set `dev.containers.copyGitConfig` and `dev.containers.dockerCredentialHelper` to `false` and `dev.containers.gitCredentialHelperConfigLocation` to `none` in your user settings.

## Docker

- **Linux:** Docker Engine, with your user allowed to run `docker`.
- **macOS:** Docker Desktop.
- **Windows:** Docker Desktop with the WSL2 backend. Clone inside the WSL2 file system.

The image build needs BuildKit: `docker buildx version` must succeed with the configuration the client uses. Docker Desktop includes it; on Linux, install the Buildx plugin with Docker Engine. Without it the client falls back to the legacy builder and the build stops with `TARGETPLATFORM is empty`.

## Clone

Fork the repository on GitHub, then clone your fork (or clone the repository itself). Use a standalone clone: a linked worktree or submodule keeps its Git data outside the folder the container mounts, and setup refuses it.

```sh
git clone https://github.com/<you>/workflow.git
cd workflow
```

## Open the container

In VS Code with the Dev Containers extension, open the folder and run **Dev Containers: Reopen in Container**. Or use the pinned command line client, which needs Node on the host:

```sh
npx --yes @devcontainers/cli@0.89.0 up --workspace-folder .
npx --yes @devcontainers/cli@0.89.0 exec --workspace-folder . bun run verify
```

In the editor, run `bun run verify` in the container's terminal.

## Credential-free check

To check a change without an editor and its integrations, run the two CLI commands above from a shell that has no agent or credential, with isolated client configuration:

```sh
config="$(mktemp -d)"
mkdir "$config/cli-plugins"
if [ -e "$HOME/.docker/cli-plugins/docker-buildx" ]; then
  ln -s "$HOME/.docker/cli-plugins/docker-buildx" "$config/cli-plugins/docker-buildx"
fi
env -u SSH_AUTH_SOCK GIT_CONFIG_GLOBAL=/dev/null DOCKER_CONFIG="$config" \
  npx --yes @devcontainers/cli@0.89.0 up --workspace-folder .
env -u SSH_AUTH_SOCK GIT_CONFIG_GLOBAL=/dev/null DOCKER_CONFIG="$config" \
  npx --yes @devcontainers/cli@0.89.0 exec --workspace-folder . bun run verify
```

The link keeps the Buildx plugin visible where it is installed in your own Docker configuration, as Docker Desktop on macOS does.

With an empty Docker configuration the client forgets your context. If it then cannot reach Docker (usual on macOS), also set `DOCKER_HOST` to the endpoint that `docker context ls` shows for your current context.

The container mounts the workspace and nothing else from your machine. It runs as the unprivileged `vscode` user with no Linux capabilities and no way to gain privileges.

## What setup does

`scripts/dev/post-create` runs `npm ci`, then sets this clone's `core.hooksPath` to `.githooks` when it has no value, so commits are formatted. A value you already set is kept, with a warning. It adds no account and changes no tracked file.

## When setup fails

- **`npm ci` failed:** check network access, then run `scripts/dev/post-create` inside the container again. Git settings are unchanged until it succeeds.
- **Git reports dubious or unsafe ownership:** the clone belongs to another user. Clone it again as the user who runs Docker.
- **Not an ordinary clone:** you opened a linked worktree. Make a standalone clone and open that.
- **A tool is missing:** remove the container and rebuild it.

## Remove and rebuild

Your files stay in the clone on your machine. To replace only the container:

```sh
npx --yes @devcontainers/cli@0.89.0 up --workspace-folder . --remove-existing-container
```

In VS Code, run **Dev Containers: Rebuild Container**.

## Without a container

Install Bun and Python 3.10 or later, run `npm ci`, then `bun run verify`. The commit hook also needs `dprint` and `ruff` on your `PATH`. This native lane stays supported; [retiring the legacy host setup](devcontainer-retirement.md) describes which manual steps the contributor container replaces.

## Agent lifecycle work

The container covers contribution and verification. Planning, reviewing, implementing and landing changes with agents still follows the current lane: linked worktrees, the [workflow guide](WORKFLOW.md) and the [isolated session profile](isolated-session-profile.md).

## Adopting in another repository

Each repository owns its configuration, setup, verification and release. Starters are in [templates/devcontainer/](../templates/devcontainer/):

- **`spoke/`** is a single-image configuration with an example setup hook, [`scripts/dev/container-setup`](#workflow-install-during-setup), and an example thin child Dockerfile.
- **`governance/`** builds locally from its own copy of the base recipe. It names no hub image, bundle or pin, so it works before the hub image exists. Policy generation and the first governance revision are not part of it.

The [first live release](workflow-release.md#fixtures-and-the-first-live-release), `workflow-bundle-f66b9da334ac`, published the public image. Take the digest from that release's `release-manifest.json`, and commit no placeholder as one. The release proves no container readiness, contributor readiness or activation.

### Pin the base image

Render the spoke from a clone of this repository with the reviewed digest, then copy the result into your repository:

```sh
python3 templates/devcontainer/check_starter.py render \
  --template templates/devcontainer/spoke \
  --image <registry>/<repository>@sha256:<64 hex digits> \
  --out <new directory>
```

A repository that needs its own tools adds `--dockerfile`. That writes `.devcontainer/Dockerfile`, whose `FROM` line pins the same base by digest; add only your own locked, checksum-verified tools below it. A repository that already has a Dockerfile pins the base the same way in its `FROM` line.

After committing, check the repository:

```sh
python3 <workflow clone>/templates/devcontainer/check_starter.py check .
```

To preview a development server, the configuration may also set:

- `forwardPorts`: a list of distinct integers from 1 to 65535. Strings such as `host:port` are refused.
- `portsAttributes`: an object keyed by ports listed in `forwardPorts`, written as strings. Each value may set only `label` (1 to 64 printable characters) and `onAutoForward` (`notify`, `openBrowser`, `openBrowserOnce`, `openPreview`, `silent` or `ignore`).

`hostRequirements` stays refused until timings justify a bounded value.

The checker refuses a tag or unresolved placeholder, a `FROM` without a digest, mounts, features, host-side hooks, host environment variables, other run arguments, a root user and a setup hook that is not a tracked file. A setting it refuses needs your own review; it does not mean the setting is always wrong.

### Workflow install during setup

The spoke hook installs locked dependencies first: `bun install --frozen-lockfile` when `bun.lock` is tracked, otherwise `npm ci` when `package-lock.json` exists, each within 600 seconds.

To have setup install the workflow too, commit the installer copy and `scripts/dev/workflow.lock.json` as in [Clone-local workflow install](consumer-adoption.md#clone-local-workflow-install). Without a tracked lock, setup does nothing more.

**Trust rule.** Setup runs `python3 scripts/dev/install-workflow.py install` only when `HEAD` is attached to local `main`, the installer's trusted ref, because `install` also writes the launcher that reviewer sessions run. A refusal fails setup with the installer's exit status. On another branch, with a detached `HEAD` or without a local `main`, setup prints one line, leaves `.workflow/` as it is and succeeds. To install then, run this from a checkout of `main`:

```sh
python3 scripts/dev/install-workflow.py install
```

The rule does not make fork code safe. The hook comes from the checked-out branch, so a branch that changes the hook can get around the rule. [Read fork code](#before-you-open-fork-code) before you open it in a container.

`install` writes links that hold absolute paths. After setup inside a container has installed, a session on the host that uses the same clone is refused until you run `install` again on the host.

### Change or restore a pin

Change the digest in one commit and rebuild with `--remove-existing-container`. To go back, revert that commit and rebuild: the previous image returns and your commits stay in the clone. When the V1 adoption change arrives, update or restore the image, workflow bundle and source pins together, in one commit and one revert.

### Checklist for each adopter

| Adopter    | Start from                   | Keep and verify in your own repository                                                                                                           | Owner and adoption evidence                                     |
| ---------- | ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------- |
| governance | `governance/` (local build)  | Your policy-generation checks. Publish your first revision before the hub pins it.                                                               | governance maintainer; the governance repository's pull request |
| `web-ml`   | `spoke/` with `--dockerfile` | Your registered Zig and Emscripten WASM verification, with the toolchain in your overlay.                                                        | `web-ml` maintainer; the `web-ml` pull request                  |
| Samata app | `spoke/` with `--dockerfile` | Your locked browser and app checks, including the existing Firefox and WebKit lanes. Consume only pinned public `web-ml` packages and contracts. | app maintainer; the app repository's pull request               |
| datasets   | `spoke/` with `--dockerfile` | A locked Python environment and your valid and invalid metadata check.                                                                           | datasets maintainer; the datasets repository's pull request     |

In each repository:

- [ ] Render or copy the starter and replace the setup hook's dependency step with your frozen dependency install.
- [ ] To install the workflow during setup, commit the installer copy and lock. Setup then installs automatically on local `main` ([trust rule](#workflow-install-during-setup)). Governance pins no workflow bundle, so its hook does not install one.
- [ ] Confirm that the verification command you document is the one in your `AGENTS.md`.
- [ ] Run `check_starter.py check` on the committed configuration.
- [ ] Verify in a fresh clone on each architecture you will claim, and record the run. A run on one architecture says nothing about the other.
- [ ] Keep a native route for contributors who do not use a container.
- [ ] Have your own maintainer review and land the change before you advertise support.

This repository's hosted job exercises the starters with synthetic fixtures only. It needs no sibling checkout or unpublished sibling code, and it does not certify any sibling.

## What has been exercised

Hosted jobs build the image and run the command line route on native `linux/amd64` and `linux/arm64` with Docker Engine. The repository's own verification was also run once in the VS Code editor route on macOS 27.3 (arm64) with Docker Desktop 4.103.0, VS Code 1.151.1 and Dev Containers 0.491.0. That session forwarded the macOS SSH agent with no key in it; the command above that turns forwarding off has not been exercised. No other editor or desktop host is advertised as tested.

## Release handoff

The [first live release](workflow-release.md#fixtures-and-the-first-live-release) published the image and the bundle. Adopters take the image digest from its `release-manifest.json`, and no placeholder is committed as a digest. The release proves no container readiness, contributor readiness or activation. The [release handoff](devcontainer-release-handoff.md) records the hosted run that tested the recipe, the gates still open, the cut order and the rollback conditions for maintainers.

## Desktop SSH access

A maintainer can opt in to SSH access for a desktop client with `scripts/dev/desktop`. It is separate from the contributor container, which stays as described above. See [desktop SSH access](desktop-agents.md).

## Unattended runs

A maintainer can run one command on a disposable copy of a bundle with restricted network access with `scripts/dev/unattended`. It is separate from the contributor container. See [unattended runs](unattended-dev-containers.md).
