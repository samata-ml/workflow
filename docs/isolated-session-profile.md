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

3. Start the client from the clone with its variables. Claude Code keeps your real `HOME`, because it finds its macOS keychain sign-in through it, and takes its configuration from `CLAUDE_CONFIG_DIR`. Codex takes `HOME`, from which it reads user skills, and `CODEX_HOME`, whose directory must exist:

   ```bash
   cd /path/to/clone
   CLAUDE_CONFIG_DIR="$profile/.claude" claude
   ```

   ```bash
   cd /path/to/clone
   mkdir -p "$profile/.codex"
   HOME="$profile" CODEX_HOME="$profile/.codex" codex
   ```

4. Sign in under the profile. A client keeps its sign-in state with its configuration under the profile, so the first session in a new profile asks you to sign in. Do not copy credentials from your real home directory into the profile.

## Supported clients

The supported clients are Claude Code and Codex. Antigravity, the third client that `bootstrap.sh` documents in the legacy hub, is unsupported for clone-local sessions: the [certification machine](consumer-adoption.md#client-certification) had no command-line launcher for it. A client is supported only after both checks pass:

1. It signs in and runs a session with that client's environment (recipe step 3).
2. In that session each lifecycle skill resolves through a link into the clone, and no skill resolves through the account's real home directory.

To check the second point, list the skills the client reports, then run `readlink -f "$profile/.agents/skills/<skill>"` for each lifecycle skill and confirm it ends in the clone's `global-skills/<skill>`. Check that the real home directory's own skill directories (`~/.agents/skills`, `~/.claude/skills`, `~/.gemini/config/skills`) do not appear in the client's reported skill locations.

A client that cannot sign in under the profile, or that still reads skills from the real home directory, is unsupported for new-hub sessions until the Dev Container exists. List it as unsupported in the readiness record rather than using it.

How each client locates skills, through a home override or its own configuration variable, is not assumed here. Each client's variables are recorded here and checked the same way:

- Claude Code: the real `HOME`, with `CLAUDE_CONFIG_DIR="$profile/.claude"`.
- Codex: `HOME="$profile"`, with `CODEX_HOME="$profile/.codex"`.

A Claude Code signed in with a claude.ai account syncs the account's skills and plugins into the profile at session start and offers the account's claude.ai connectors and the Artifact tool. Give a hub profile the four keys that turn these off, by adding them to the JSON object in `$profile/.claude/settings.json`:

```json
{ "disableClaudeAiConnectors": true, "enableArtifact": false, "syncClaudeAiPlugins": false, "syncClaudeAiSkills": false }
```

A signed-in Codex offers skills from the account's plugins and the account's apps. Add this table to `$profile/.codex/config.toml`, keep `features.connectors` unset or `false`, and remove any `$profile/.codex/plugins/cache/`:

```toml
[features]
apps = false
plugins = false
remote_plugin = false
```

In a hub profile `$profile/.claude/skills` is a link to `$profile/.agents/skills`, so skills synced by Claude Code also reach the directory that Codex reads. Remove any `skills/synced/` or `plugins/synced/` that an earlier session wrote. [Account sync](consumer-adoption.md#account-sync) and [account isolation](consumer-adoption.md#account-isolation) have the sources.

## After the clone-local install

Adopting repositories use the [clone-local workflow install](consumer-adoption.md#clone-local-workflow-install): `install_workflow.py` builds the profile in the clone's `.workflow/profile/`, and `session` sets each [client's variables](consumer-adoption.md#client-environment) to point into it. Adopters use the installer. This hub keeps `scripts/dev/profile-skills.py`, because its sessions use the skills of the clone they work in.
