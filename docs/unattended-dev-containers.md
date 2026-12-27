# Unattended runs with restricted egress

`scripts/dev/unattended` runs one command on a disposable copy of a Git bundle, without your checkout, your accounts or open network access. It starts only when you invoke it. The [contributor Dev Container](dev-containers.md) needs none of it.

## Requirements

- Native Linux with Python 3.11 or newer and Git.
- A local Docker daemon with Docker Engine 28 or newer, BuildKit and Docker Compose. A remote daemon is refused.
- A complete Git bundle that you have reviewed, and the full ID of the commit to run.

Run the launcher from a checkout you trust: it builds its images from that checkout.

## Run a command

```sh
git bundle create /tmp/review.bundle <branch>
scripts/dev/unattended run --bundle /tmp/review.bundle --commit <full commit ID> -- bun run verify
```

The launcher checks the bundle and the commit, checks it out in a new volume and, when there is a `package-lock.json`, runs `npm ci --ignore-scripts` with no credential present. Only then does it start your command, as `vscode`, in `/workspace/repo`. Everything after `--` goes to the command unchanged.

The exit status is the command's. `125` means that the launcher itself failed, for example on the bundle, the commit, the guard, the proxy or the runtime limit, and `2` is a usage error. When the run ends, fails or is interrupted, the launcher removes that run's containers, networks and volume. It keeps the built images. It never pushes or publishes.

## Keep the changes

Nothing survives the run unless you ask for it:

```sh
scripts/dev/unattended run --bundle <file> --commit <oid> --patch-out changes.patch -- <command>
```

The patch holds the tracked changes since that commit. Untracked files are left out, and an existing file is never overwritten. Treat the patch as untrusted and review it before applying it.

## Give it a credential

No credential is needed or passed by default. For a short-lived, scoped one:

```sh
scripts/dev/unattended run --bundle <file> --commit <oid> --secret-file <path> -- <command>
```

The command finds a copy in the file named by `WORKFLOW_SECRET_FILE`, in memory, readable only by its user and removed at exit. It is not put in the image, the environment or the arguments. Because the command could print it, the launcher discards all of the command's output and reports only the exit status. A credentialled run cannot export a patch.

The command can send whatever it reads, including the credential, to an allowed destination. Give it only data that those services may receive, and revoke the credential afterwards.

## What the command can reach

- Its own loopback.
- An HTTPS `CONNECT` proxy, given in `HTTPS_PROXY`, for port 443 of `api.anthropic.com`, `api.openai.com` and `generativelanguage.googleapis.com`. A client that ignores the proxy variable cannot connect.

Everything else is dropped, including DNS, UDP, the host, the local network, cloud metadata addresses and IPv6. The proxy resolves the names itself and refuses a name with any private or reserved answer. The tunnel does not inspect traffic; your client verifies TLS. Adding a name means a reviewed change to `devcontainer/unattended/config.json`, which also sets the time, memory and process limits.

The command has no capabilities and `no-new-privileges`. No host folder, Docker socket, personal credential or published port is attached. Review and sandbox settings of the client you run are its own; this profile does not change them. The container is a boundary for network and files, not a guarantee against a kernel or Docker fault.

## Check the restrictions

```sh
scripts/dev/unattended verify-egress
```

It runs the same path with a synthetic bundle and prints one `PASS` or `FAIL` line per probe and a final `RESULT` line. One probe opens a TLS connection to `api.anthropic.com` without credentials.

## What has been exercised

The reference is the hosted `devcontainer-unattended` job on native `linux/amd64` with Docker Engine and Compose, using synthetic bundles and a synthetic credential. The [recorded run](https://github.com/samata-ml/workflow/actions/runs/52012260731/job/160817143829) passed at head `19edaecb697d797cb76c4a3ab8eab70dc93bdf42` on runner image `ubuntu24 20261129.29.1` with Docker server `28.0.4` and Compose `2.38.2`. macOS with Docker Desktop, Windows and `linux/arm64` are not exercised and are not supported.
