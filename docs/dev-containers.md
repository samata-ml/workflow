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

Install Bun and Python 3.10 or later, run `npm ci`, then `bun run verify`. The commit hook also needs `dprint` and `ruff` on your `PATH`.

## Agent lifecycle work

The container covers contribution and verification. Planning, reviewing, implementing and landing changes with agents still follows the current lane: linked worktrees, the [workflow guide](WORKFLOW.md) and the [isolated session profile](isolated-session-profile.md).

## What has been exercised

Hosted jobs build the image and run the command line route on native `linux/amd64` and `linux/arm64` with Docker Engine. No editor or desktop host has been recorded yet, so none is advertised as tested.
