# Desktop SSH access

`scripts/dev/desktop` gives a desktop client SSH access to a container that holds one of your clones. It is opt-in and only for this machine. The [contributor Dev Container](dev-containers.md) needs none of it and opens no SSH listener.

## Requirements

- Python 3.11 or newer on the host.
- A local Docker daemon with Docker Engine 28 or newer and BuildKit. A remote daemon is refused.
- A standalone clone with a `.git` directory, owned by you. Linked worktrees are refused.
- An SSH key pair. The launcher reads only the public key file.

## Start

Run the launcher from a checkout you trust; it builds the image from that checkout, not from the clone you mount:

```sh
scripts/dev/desktop up --workspace <clone> --public-key ~/.ssh/<key>.pub
```

The port is `127.0.0.1:42201` unless you pass `--port`. The launcher prints the host-key fingerprint, an SSH configuration block and a `known_hosts` line:

1. Add the block to `~/.ssh/config`. It sets `IdentitiesOnly yes`, `ForwardAgent no` and `StrictHostKeyChecking yes`.
2. Check the fingerprint against the one in the launcher's output, then add the line to the `known_hosts` file that the block names.

The alias is `dc-<clone directory>`, and the clone is mounted at `/workspaces/<clone directory>`. Two clones with the same directory name get the same alias, so rename one. For a clone in `workflow`, install the dependencies once and verify:

```sh
ssh dc-workflow 'cd /workspaces/workflow && scripts/dev/post-create'
ssh dc-workflow 'cd /workspaces/workflow && bun run verify'
```

The session user is `vscode`, with your numeric user and group IDs. SFTP works on the same alias.

## Stop, keep or remove

```sh
scripts/dev/desktop down --workspace <clone>
```

This removes the container and its network. It keeps your clone and the volumes. Each clone has its own host key in the volume `workflow-desktop-<id>-hostkey`, so the fingerprint stays the same across restarts.

The home folder is discarded with the container. For a clone you trust, `up --persist-account-state` keeps it in the private volume `workflow-desktop-<id>-home`, including anything a client stores there, such as a provider login. Remove a volume with `docker volume rm <name>` when you no longer want its contents. If you remove the host-key volume, the next fingerprint differs and SSH refuses to connect until you check the new one and replace the `known_hosts` line.

If `up` reports the wrong owner for the home volume, run the repair command it prints. It changes that volume only.

## What the server allows

- Only the public key you chose, for `vscode`. No root, password or keyboard-interactive login.
- A shell, commands and SFTP. No agent, X11, TCP, socket or tunnel forwarding.
- The published port is on `127.0.0.1` only, on its own bridge network in NAT mode.
- The session has no effective capabilities, no `sudo` and `no-new-privileges`. The daemon starts with `AUDIT_WRITE`, `CHOWN`, `KILL`, `SETGID`, `SETUID` and `SYS_CHROOT` and no other capability.
- The only host files mounted are the clone. No home folder, Docker socket or host credential is mounted.

Anyone who can reach your Docker daemon controls the container, and code in the clone runs with whatever you put in the session. Log in to a provider only inside a session for a clone you trust.

## Desktop agent applications

These notes are not exercised. No desktop agent application has been tested against this server, and none is advertised as supported.

- **Claude Code desktop:** add an SSH connection that uses the `dc-<clone directory>` alias and open `/workspaces/<clone directory>`.
- **Codex desktop:** add a remote SSH host with the same alias and open the same folder.

In either client, work in that ordinary clone and turn off any mode that creates a Git worktree: a linked worktree breaks the contributor setup. Log in inside the session, explicitly. If a client needs forwarding, root or another relaxed server setting, treat it as unsupported; do not change the server configuration.

## What has been exercised

The supported contract is a standard SSH command or SFTP session. Its reference is the hosted `devcontainer-desktop` job on native `linux/amd64`, whose runs record the runner image, Docker server version and OpenSSH client. The [recorded run](https://github.com/samata-ml/workflow/actions/runs/51680763016/job/159755357808) passed at head `14237a482e5ff5631078fa6d91159823c1caf593` with:

- Runner image: `ubuntu24 20261129.29.1`.
- Docker server: `28.0.4`.
- OpenSSH client: `OpenSSH_9.6p1 Ubuntu-3ubuntu13.20, OpenSSL 3.0.13 30 Jan 2024`.

Not exercised: desktop agent applications, macOS with Docker Desktop and `linux/arm64`.
