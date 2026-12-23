# Isolated session profile

New-hub sessions take their skills from the clone they work in, never from skill links in a home directory. Until the Dev Container exists, an isolated profile gives each client an empty home that holds only links into this clone.

## When to use it

Use it for every agent session in `samata-ml/workflow` and `samata-ml/web-ml`. The legacy hub's global skill links, which `bootstrap.sh` creates under the real home directory, serve `samata-ml` only. A session that loads them would run legacy skills against a new-hub clone.

## Recipe

1. Choose an empty directory outside every clone for the profile, for example one profile per repository:

   ```bash
   profile=/path/to/profiles/workflow
   mkdir -p "$profile"
   ```

2. From the clone, link the clone's skills into the profile:

   ```bash
   HOME="$profile" python3 scripts/dev/profile-skills.py
   ```

   The script links each `global-skills/*` skill into `$profile/.agents/skills`, makes `$profile/.claude/skills` and `$profile/.gemini/config/skills` links to that directory, and links `subagents/codebase-scout.md` as `$profile/.claude/agents/codebase-scout.md`. It refuses when `HOME` is the account's real home directory or is not an absolute path, writes nothing outside the profile and is safe to rerun.

3. Start the client from the clone with the same `HOME`:

   ```bash
   cd /path/to/clone
   HOME="$profile" claude
   ```

   Start Codex (`codex`) and Antigravity the same way.

4. Sign in under the profile. A client keeps its sign-in state under its home, so the first session in a new profile asks you to sign in. Do not copy credentials from your real home directory into the profile.

## Supported clients

The supported clients are Claude Code, Codex and Antigravity, the three that `bootstrap.sh` documents in the legacy hub. A client is supported only after both checks pass:

1. It signs in and runs a session with `HOME` set to the profile.
2. In that session each lifecycle skill resolves through a link into the clone, and no skill resolves through the account's real home directory.

To check the second point, list the skills the client reports, then run `readlink -f "$profile/.agents/skills/<skill>"` for each lifecycle skill and confirm it ends in the clone's `global-skills/<skill>`. Check that the real home directory's own skill directories (`~/.agents/skills`, `~/.claude/skills`, `~/.gemini/config/skills`) do not appear in the client's reported skill locations.

A client that cannot sign in under the profile, or that still reads skills from the real home directory, is unsupported for new-hub sessions until the Dev Container exists. List it as unsupported in the readiness record rather than using it.

How each client locates skills, through a home override or its own configuration variable, is not assumed here. If `HOME` alone is not enough for a client, record the extra variable that the client documents and check it the same way.

## After the clone-local install

Adopting repositories use the [clone-local workflow install](consumer-adoption.md#clone-local-workflow-install): `install_workflow.py` builds the profile in the clone's `.workflow/profile/`, and `session` sets `HOME` to it. This hub keeps `scripts/dev/profile-skills.py`, because its sessions use the skills of the clone they work in.
