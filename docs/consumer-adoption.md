# Consumer adoption

## Formatting and baseline adoption

After this workflow is integrated, adopt formatting in separate `web-ml` and `samata-ml` sessions. The maintainer installs `dprint` and warms the pinned Markdown plugin cache online before offline hooks are used. Ensure Prettier is installed in the primary checkout; `web-ml` also needs `zig` on `PATH`. If a consumer configures Ruff, install `ruff` too. Keep each consumer's existing language-specific configuration and verification commands.

1. Copy `templates/githooks/pre-commit` to `.githooks/pre-commit` with executable mode, and copy `templates/formatting/{.editorconfig,.prettierignore,dprint.json}` to the consumer root. Review the excludes for the consumer without removing archive protection. Adopt the updated shared `implement` skill, whose `scripts` directory contains both `format_repo.py` and `git_land.py`.
2. Register `format` as `python3 "$HOME/.agents/skills/implement/scripts/format_repo.py" --write` and `format:check` with `--check`; remove formatting from routine `verify`. Copy the matching `AGENTS.md` and Claude permission updates without discarding consumer-specific rules. Verify the tracked hook and formatter work from a linked worktree without its own `node_modules`.
3. The maintainer sets `core.hooksPath` after adoption with `git config core.hooksPath .githooks` and, once `.git-blame-ignore-revs` exists, `git config blame.ignoreRevsFile .git-blame-ignore-revs`. Create that file with a comment, run the one-time `bun run format`, then run `bun run format:check` and the consumer's normal verification. `web-ml` formats Prettier, Markdown and Zig; `samata-ml` formats Prettier and Markdown. Add Ruff only when the repository has its own Ruff configuration.
4. Commit the mechanical baseline separately and land through the approved workflow. After integration, append the final baseline commit SHA on the integrated branch to `.git-blame-ignore-revs`; do not record a pre-rebase SHA. Check that archived plans and requests remain byte-identical. Future staged files are formatted by the hook and changed files are checked by `git:land`.

This guide is a one-time setup for a consumer repository (`web-ml`, `samata-ml`, or another repository that uses these skills). Agents do not need it during normal sessions, which is why it is not in the consumers' `AGENTS.md`.

## 1. Instructions

1. Copy `templates/<repo>-AGENTS.md` to the consumer's `AGENTS.md`, delete the "Staged Template" line, and keep `CLAUDE.md` as a symlink to `AGENTS.md` and `GEMINI.md`, if used, as a symlink or a one-line `@./AGENTS.md` import; skills read neither when it adds no rules of its own.
2. Keep the `## Repository boundary` section accurate. `create-plan`, `verify-plan` and `review-codebase` enforce it.
3. A library repository that accepts consumer requests creates `specification/requests/README.md`. For pending intake, include the rules in §4 below.
4. Start the consumer's agent sessions through the [isolated session profile](isolated-session-profile.md), which links the lifecycle skills from the workflow clone; link a domain skill into the profile's `.agents/skills` the same way.
5. Add a root `.ignore` (honoured by ripgrep, Grep and Glob) listing `specification/plans/archive/`, `specification/plans/history/` and `specification/requests/archive/`, so routine searches skip archived records. Read those files by explicit path; `review-codebase` takes archived plan names from the index.
6. Keep `specification/plans/README.md` to a title, one line pointing to `agent-workflow/docs/WORKFLOW.md` for the lifecycle, and the plan table. Do not restate the lifecycle, `AGENTS.md` sections or adoption history there, and keep each Description cell to 250 bytes or fewer (`plans:check` warns above that).

## Clone-local workflow install

An adopting repository installs one reviewed workflow revision into an ignored `.workflow/` directory of its own clone. It needs Python 3.9 or later (Codex sessions need Python 3.11 or later, for `tomllib`), Git and no credentials, home install or sibling checkout. This replaces step 4 of §1 for adopters; the `samata-ml/workflow` hub keeps its own [isolated session profile](isolated-session-profile.md).

### Set up

1. Add `.workflow/`, `.claude/settings.local.json`, `.claude/worktrees/` and `.worktrees/` to `.gitignore`. Every worktree directory inside the primary checkout must be ignored, or the reviewer guard refuses it.
2. Copy `templates/public-release/install_workflow.py` from the reviewed workflow commit to `scripts/dev/install-workflow.py`.
3. Commit `scripts/dev/workflow.lock.json`, starting from `templates/public-release/workflow.lock.example.json`. Take `commit` and `bundle.sha256` from the release's `release-manifest.json`, set both bundle URLs to that release's tag, list the skills to install in sorted order, and keep the signer. Copy `image` from the release manifest too, or delete `image` from the lock when the release has none. The lock pins cosign by version and per-platform SHA-256. Check those digests against the cosign release when you change them.
4. Install, from a checkout of the trusted ref (local `main`) only, because `install` also writes the launcher that reviewer sessions run:

   ```bash
   python3 scripts/dev/install-workflow.py install
   ```

   In a [Dev Container](#dev-container-adoption) made from the spoke starter, setup runs this command itself, but only when `HEAD` is attached to local `main`. On another branch, with a detached `HEAD` or without a local `main`, it skips the install and leaves `.workflow/` as it is. Then run the command above from a checkout of `main`. The [trust rule](dev-containers.md#workflow-install-during-setup) gives the reason and its limits, including why a host session needs a new `install` on the host after a container has installed.

`verify` makes the same checks without installing and prints one JSON result. When the lock has `image`, `verify` also checks, anonymously, that the registry serves an index with exactly that digest, that it holds `linux/amd64` and `linux/arm64`, and that its cosign signature matches the lock's signer. `image.reference` is a repository name without tag or digest. `install` does not check the image, so run `verify` after you change the pin. Exit status `0` is success, `1` a verification or guard failure and `2` a usage or lock-format error.

Downloading needs `github.com`, the release asset host it redirects to (`release-assets.githubusercontent.com` or `objects.githubusercontent.com`) and the Sigstore TUF host (`tuf-repo-cdn.sigstore.dev`). Once the lock gains `image`, `verify` also needs `ghcr.io` and the blob host it redirects to (`pkg-containers.githubusercontent.com`).

One install serves the primary checkout and every linked worktree, at the primary checkout's `.workflow/`. A clone whose Git directory is not named `.git` (bare or separate Git directory) is refused. Every command also refuses when `.workflow/` is not ignored, or when the current worktree, the primary checkout or the trusted ref tracks anything under `.workflow/`, because checking out such a branch would silently replace installed files.

Links in installed skills that leave the bundle point at the reviewed commit on `github.com`; see [links in the bundle](workflow-release.md#links-in-the-bundle).

### Start a session

`session --client claude-code|codex` starts the client with variables that point it into the clone-local profile, `.workflow/profile/`, so sign in once under that profile. Do not copy credentials into it. `--client` is required, and it names the client whatever its command is called, so a wrapped or bundled binary gets the right variables.

**Codex client note.** Use a packaged Codex CLI, such as the Homebrew `codex` (`/opt/homebrew/bin/codex`, codex-cli 0.180.0, the client used in rounds 4 and 5 and certified in [round 5](#client-certification)). The Codex binary bundled in the VS Code extension (0.180.0-alpha.5.1) cannot start a second isolated session: its `codex-package.json` names a `bin/codex-exec-server` that the extension does not ship, so the launch fails with `this CLI has no complete local package`. That is a limit of the extension's binary, not of the launcher.

**Author sessions** run only on maintainer branches. They need the install to match the worktree's lock, so run `install` again after the lock changes.

Every session, in either role, starts only when the [skill directory check](#skill-directory-check) passes.

**Reviewer sessions** start only through the trusted launcher that `install` copied from the verified bundle. Run it from the reviewer's session worktree, and never run anything from the reviewed workspace, including its `scripts/dev/install-workflow.py`. `<primary>` is the primary checkout's absolute path, and `--reviewed-ref` names the branch the session will `git:sync` onto (`HEAD` when the worktree is already at the commit under review).

| Client      | Author                                                                                         | Reviewer                                                                                                                                |
| ----------- | ---------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| Claude Code | `python3 scripts/dev/install-workflow.py session --role author --client claude-code -- claude` | `python3 <primary>/.workflow/bin/install_workflow.py session --role reviewer --client claude-code --reviewed-ref plan/<slug> -- claude` |
| Codex       | `python3 scripts/dev/install-workflow.py session --role author --client codex -- codex`        | `python3 <primary>/.workflow/bin/install_workflow.py session --role reviewer --client codex --reviewed-ref plan/<slug> -- codex`        |

Antigravity is unsupported for clone-local sessions, because the certification machine had no command-line launcher for it, and `--client` does not accept it.

### Client environment

`session` passes its own environment to the client, except that it always sets these variables itself. It never passes on your own `CLAUDE_CONFIG_DIR` or `CODEX_HOME`. `<profile>` is the absolute path of `.workflow/profile`, and `inherited` means the value `session` was started with.

<!-- client-environments -->

| `--client`    | `HOME`      | `CLAUDE_CONFIG_DIR` | `CODEX_HOME`       | `ENABLE_CLAUDEAI_MCP_SERVERS` | `CLAUDE_CODE_DISABLE_ARTIFACT` |
| ------------- | ----------- | ------------------- | ------------------ | ----------------------------- | ------------------------------ |
| `claude-code` | `inherited` | `<profile>/.claude` | `<profile>/.codex` | `false`                       | `1`                            |
| `codex`       | `<profile>` | `<profile>/.claude` | `<profile>/.codex` | `false`                       | `1`                            |

The last two turn off claude.ai connectors and the Artifact tool in Claude Code ([account isolation](#account-isolation)); Codex ignores them. `session` replaces any value you set for them. Claude Code keeps your real `HOME`, because it finds its macOS keychain sign-in through it. Codex gets the profile as `HOME`, because it reads user skills from `$HOME/.agents/skills`, which `CODEX_HOME` does not move, and no documented Codex setting turns that directory off.

### Account sync

Claude Code signed in with a claude.ai account downloads the account's and organisation's skills into `skills/synced/` ([skills](https://code.claude.com/docs/en/skills), "Skills synced from claude.ai") and plugins into `plugins/synced/` ([plugin loading](https://code.claude.com/docs/en/plugins/loading), "Plugins synced from claude.ai") of its configuration directory at session start. These come from your account, not from a reviewed commit.

`install` turns both off in `.workflow/profile/.claude/settings.json`, which it creates with the keys of [account isolation](#account-isolation). That is the profile's user settings file. Claude Code honours the two keys there and ignores them in a project's `.claude/settings.json`, so a reviewed branch cannot turn sync back on ([settings](https://code.claude.com/docs/en/settings), exceptions to managed settings precedence). `install` never rewrites an existing file, so your other settings stay.

Unset the variable `CLAUDE_CODE_SYNC_SKILLS` before `session` if your shell sets it. `session` passes it through, and whether it takes precedence over the setting is not documented.

### Account isolation

Account content and account tools do not reach an isolated session, and reviewer sessions above all, because they read untrusted changes. Round 3 found that, besides synced skills, Claude Code offered the account's claude.ai connectors and the claude.ai Artifact tool, and Codex offered skills from plugins of the signed-in OpenAI account and the account's apps. Each client's documented switch turns them off in the profile.

<!-- profile-settings -->

```json
{"disableClaudeAiConnectors": true, "enableArtifact": false, "syncClaudeAiPlugins": false, "syncClaudeAiSkills": false}
```

`install` creates `.workflow/profile/.claude/settings.json` with exactly these keys when it is absent.

- `disableClaudeAiConnectors: true` turns off the claude.ai connectors that Claude Code fetches itself; it is taken as `true` from any settings scope, even when a managed source sets `false` ([MCP](https://code.claude.com/docs/en/mcp), disable claude.ai connectors; [settings](https://code.claude.com/docs/en/settings), exceptions to managed settings precedence). `session` also sets `ENABLE_CLAUDEAI_MCP_SERVERS=false`, which stops Claude Code fetching claude.ai MCP servers ([environment variables](https://code.claude.com/docs/en/env-vars)).
- `enableArtifact: false` turns the Artifact tool off, and no file can turn it back on ([settings reference](https://code.claude.com/docs/en/settings-reference)). `session` also sets `CLAUDE_CODE_DISABLE_ARTIFACT=1` ([environment variables](https://code.claude.com/docs/en/env-vars)). In round 3 the tool appeared as `mcp__claude-artifacts__*`; round 4 checks that it is gone.
- The sync keys are those of [account sync](#account-sync).

<!-- codex-features -->

```toml
[features]
apps = false
plugins = false
remote_plugin = false
```

`install` creates `.workflow/profile/.codex/config.toml` with exactly these lines when it is absent. `features.apps` enables app (connector) integrations and `features.remote_plugin` the remote plugin catalog ([configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference), `[features]`). `features.plugins` turns plugins on as a whole: `codex features list` reports it as a stable feature, on by default, and the reference lists it only for managed `requirements.toml` files. Round 4 showed that `apps` and `remote_plugin` alone are not enough: cached account plugins still loaded, and the interactive client downloaded them into `plugins/cache/` during a session. [openai/codex#28443](https://github.com/openai/codex/issues/28443) reports `plugins = false` as the setting that stops cached plugins being offered. Codex treats `features.connectors` as a legacy alias of `features.apps` that wins over it, so `connectors = true` turns apps back on even beside `apps = false`. Codex also layers each `.codex/config.toml` of a trusted project, from the repository root down to the working directory, over the profile.

Neither `install` nor `session` ever rewrites these files once they exist, because each client writes its own state into them. For a profile made by an earlier install, add the missing keys yourself (keep your other keys), or remove the file and run `install`. Neither ever deletes `<profile>/.codex/plugins/cache/` either: the [skill directory check](#skill-directory-check) refuses while it holds anything, and you remove it.

Claude Code's built-in mods, such as `easel` (a chart tool), and its bundled skills ship with Claude Code and read no account content. No documented setting turns a built-in mod off; disable it in `/plugin` (Built-in tab) inside the profile if a review must not use it. A Claude Code reviewer session prints a note saying so before it starts. Codex's own `.codex/skills/.system/` skills ship with Codex and stay.

### Skill directory check

Claude Code reads the profile's skills from `.claude/skills/` and Codex from `.agents/skills/`. They are two directories, so what one client writes does not reach the other. After its other checks, `session` refuses, naming every offending path, when:

- the client's skill directory holds anything but the links that `install` manages. A `synced/` or `.trash/` directory, a `.DS_Store` file, a link you added or a link pointing elsewhere each count;
- for `claude-code`, `.workflow/profile/.claude/plugins/synced/` exists;
- for `claude-code`, `.workflow/profile/.claude/settings.json` is missing, is not a JSON object or does not hold every key of [account isolation](#account-isolation) with exactly its value (other keys are fine);
- for `codex`, `.workflow/profile/.codex/config.toml` is missing, is not valid TOML, or does not set `features.apps`, `features.plugins` and `features.remote_plugin` to `false`, or sets `features.connectors` to anything but `false`;
- for `codex`, `.workflow/profile/.codex/plugins/cache/` holds anything (each entry is named);
- for `codex`, a project `.codex/config.toml` at the workspace root or in a directory between it and the current directory is not valid TOML or sets `features.apps`, `features.connectors`, `features.plugins` or `features.remote_plugin` to anything but `false`;
- for `codex`, `<codex> features list`, run with the session's environment in the current directory, does not report `apps`, `plugins` and `remote_plugin` as `false`, or fails. This shows what Codex resolves from every layer it reads, including aliases and managed configuration.

Neither `install` nor `session` deletes anything a client or you wrote. Remove or move the named path and start again. Turning sync off can move skills synced earlier into a `.trash/` directory, which you remove the same way. For a `settings.json` or `config.toml` without the keys, add them as in [account isolation](#account-isolation), or remove the file and run `install`. The check runs at launch, so anything written during a session is reported at the next one.

### Paths outside the profile

Each client still reads some user-level or system-level paths that the profile does not replace.

**Claude Code**

- Moved into the profile by `CLAUDE_CONFIG_DIR`, so their real-home copies are not read: user settings and their hooks, plugins and session history ([environment variables](https://code.claude.com/docs/en/env-vars): "All settings, session history, and plugins are stored under this path"), the `.claude.json` file that holds user-scope MCP servers ([the `.claude` directory](https://code.claude.com/docs/en/claude-directory)), your user `CLAUDE.md` and `rules/` ([memory](https://code.claude.com/docs/en/memory)) and credentials, whose keychain entry is keyed to the configuration directory ([authentication](https://code.claude.com/docs/en/authentication)). To check it, confirm that the profile holds its own `.claude.json`, separate from the one in your home.
- Not documented either way: `~/.claude/skills`, `~/.claude/agents`, `~/.claude/commands` and `~/.agents/skills`. [Client certification](#client-certification) checks them with a uniquely named sentinel skill, agent and command at those places, none of which may appear in the session. A Claude Code 2.1.357 session with the real `HOME` and `CLAUDE_CONFIG_DIR` set loaded the profile's `create-plan` while `~/.claude/skills` linked to another copy of it.
- From your account, turned off: claude.ai connectors and the Artifact tool ([account isolation](#account-isolation)), checked at every launch. Connectors that a cloud host delivers and desktop-app sessions are outside the terminal launcher. Built-in mods such as `easel` stay on unless you disable them in `/plugin`.
- Read from outside your home, or only written: managed settings, `managed-mcp.json` and the managed instruction file in `/Library/Application Support/ClaudeCode/` on macOS or the platform's system directory ([managed settings](https://code.claude.com/docs/en/managed-settings)), `~/.config/anthropic` sign-in profiles and your own credential variables such as `ANTHROPIC_API_KEY` ([authentication](https://code.claude.com/docs/en/authentication)), and `~/.claude/child-logs/`, which is written there and never loaded as configuration ([the `.claude` directory](https://code.claude.com/docs/en/claude-directory)).
- From your account: skills and plugins synced from claude.ai into `skills/synced/` and `plugins/synced/`. [Account sync](#account-sync) turns this off and the [skill directory check](#skill-directory-check) checks it at every launch. An administrator's managed `syncClaudeAiSkills: true` does not override the profile's `false` ([settings](https://code.claude.com/docs/en/settings)).
- Above the working directory: `CLAUDE.md` and `CLAUDE.local.md` in every ancestor directory ([memory](https://code.claude.com/docs/en/memory)). When the clone lies under your home, the home's own `CLAUDE.md` loads; `/memory` shows it.

**Codex**

- Moved into the profile: `config.toml` with its `[mcp_servers]` and profiles, `auth.json`, the global `AGENTS.md` and `AGENTS.override.md`, history and logs live under `CODEX_HOME` ([advanced configuration](https://learn.chatgpt.com/docs/config-file/config-advanced), [AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md), [authentication](https://learn.chatgpt.com/docs/auth)), and the user skill directory `$HOME/.agents/skills` ([skills](https://learn.chatgpt.com/docs/build-skills)) lies in the profile because `HOME` is replaced. Nothing under your real home is read by path.
- Read from outside your home: `/etc/codex/requirements.toml`, `/etc/codex/managed_config.toml`, `/etc/codex/skills`, the macOS managed preference domain `com.openai.codex` and cloud-managed requirements ([managed configuration](https://learn.chatgpt.com/docs/enterprise/managed-configuration), [skills](https://learn.chatgpt.com/docs/build-skills)).
- Keep the default `file` credential store. A `cli_auth_credentials_store` of `keyring` or `auto` is not certified, because how its keychain lookup behaves under a replaced `HOME` is undocumented.
- From your account, turned off: plugins from the remote catalog, which Codex caches in `plugins/cache/`, and the account's apps ([account isolation](#account-isolation)). The launch check refuses a non-empty cache and asks Codex for its effective features. Plugin or app states that a workspace administrator manages are not overridden by `config.toml`.

### Reviewer guard

At launch the guard compares Git's records with the trusted ref (default local `main`; `--trusted-ref` changes it). A path is guarded when any component begins with `.`, when its last component is one of the instruction file names below (ignoring case) or when it is the lock or the installer copy:

<!-- guarded-patterns -->

```text
**/.*
**/AGENTS.md
**/AGENTS.override.md
**/CLAUDE.md
**/CLAUDE.local.md
**/GEMINI.md
scripts/dev/workflow.lock.json
scripts/dev/install-workflow.py
```

- **R1:** no uncommitted change (staged, unstaged or untracked) touches a guarded path, a symlink or a submodule.
- **R2:** neither the workspace `HEAD` nor the tip of `--reviewed-ref` changes a guarded path, a symlink or a submodule relative to the trusted commit.
- **R3:** every guarded symlink in the trusted tree is relative and names a guarded regular file, such as `CLAUDE.md` linking to `AGENTS.md`.
- **R4:** in a linked worktree inside the primary checkout, R1 and R2 also hold for the primary checkout and its `HEAD`, whose instruction files a client loads from above.

R2 compares the two trees directly, so a branch that lags the trusted ref is also refused where the trusted ref changed a guarded path. Refresh or rebase the branch first; in the pull-request lane, refresh the plan branch from `main`.

**A branch that changes guarded paths, symlinks or submodules** (for example `AGENTS.md`, `.claude/settings.json`, `.github/workflows/` or the lock) cannot be reviewed from its own worktree. Start a reviewer session in a worktree at the trusted ref with `--reviewed-ref HEAD`, and read the branch as diff data with `git diff <trusted ref>...<branch>` and `git show <branch>:<path>`. Do not check it out in that workspace or `git:sync` onto it.

The guard checks once, at launch, and protects only configuration loaded from the workspace. It does not cover:

- commits that reach the workspace after launch other than the checked tip: a `git:sync` or checkout onto another ref, a fetch, or the reviewed ref moving. Start a new reviewer session for a moved target. The primary checkout is also checked only at launch.
- local state written by you or by running code, including ignored files such as `.claude/settings.local.json`, client state in `.workflow/profile/`, uncommitted unguarded changes and anything a `.gitattributes` filter or an index `skip-worktree` or `assume-unchanged` bit hides from `git status`. Do not start a reviewer session in a worktree an author session has used.
- files that trusted configuration names by reference (`@` imports, hook and MCP server commands, formatter configuration that `.githooks/pre-commit` reads). Keep them in guarded locations, such as `.claude/hooks/`.
- the reviewed branch's code that the reviewer runs on purpose, which runs under the trusted sandbox policy.
- directories above the primary checkout, and targets of unguarded symlinks of the trusted tree that lie outside the repository.
- client configuration outside the workspace that the profile does not replace ([paths outside the profile](#paths-outside-the-profile)): each client's system-level managed settings and policies, skills that your organisation manages and delivers by another route than claude.ai sync, Claude Code's `~/.config/anthropic` sign-in profiles and your own credential variables, and your home's `CLAUDE.md` or `CLAUDE.local.md` when the clone lies under it. You or your administrator control these, and they never come from reviewed commits.
- account features the profile cannot turn off: Claude Code's built-in mods such as `easel` (disable them in `/plugin`), claude.ai connectors that a cloud host delivers or that reach desktop-app sessions, and Codex plugin or app states that a workspace administrator manages.
- your own client command line after `--`, such as `codex --enable apps`, `codex --enable connectors`, `codex --enable plugins`, `codex -c features.remote_plugin=true`, `codex -p <name>`, `codex -C <dir>` or `claude --mcp-config <file>`, which can turn a switch back on or load other project files. Use the commands in [start a session](#start-a-session).

Running any other script from an unreviewed branch is outside this trust model.

### Roll back

Revert the lock commit and run `install` again. The previous bundle comes back, and from the image release on, the previous image pin with it. Sign-in state and other files in `.workflow/profile/` stay.

### Client certification

A client is supported only after both [supported client checks](isolated-session-profile.md#supported-clients) pass through `session --role author` and `session --role reviewer` in an adopter clone. Both need an interactive sign-in under the new profile.

**Round 1**, by the maintainer on 2026-12-23, on an arm64 Mac with an adopter clone built from `c4b32eb`, whose launcher set only `HOME`:

| Client      | Version                                             | Result                                                                                                               |
| ----------- | --------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Claude Code | 2.1.357                                             | FAIL: sign-in breaks, because Claude Code finds its macOS keychain credentials through the real `HOME`.              |
| Codex       | 0.180.0-alpha.5.1, bundled in the VS Code extension | PASS as author and reviewer. Its launch environment is unchanged when `CODEX_HOME` is not inherited, so this stands. |
| Antigravity | Not recorded                                        | Unsupported: no command-line launcher on that machine.                                                               |

**Round 2**, by the maintainer on 2026-12-24, with an adopter clone built from `ef0cd45`:

| Client      | Version | Result                                                                                                                 |
| ----------- | ------- | ---------------------------------------------------------------------------------------------------------------------- |
| Claude Code | 2.1.358 | FAIL: account skills synced into the profile's `.claude/skills`, which linked to the skill directory that Codex reads. |

Sign-in, a reply, the four real-home sentinels (skill, agent, command and user `CLAUDE.md`) and the six skill links passed. `/agents` no longer lists subagents in that version, so its result was no evidence.

**Round 3**, on separate skill directories with account sync turned off: run by the maintainer from a plain terminal, in an adopter clone rebuilt from the branch head, for Claude Code and Codex, each through `session --client <client>` as author and as reviewer. Codex is checked again because round 1 predates account sync and its skill directory handling and launch checks have changed. It passes when, for each client:

- sign-in and a reply work;
- no real-home sentinel (skill, agent, command or user `CLAUDE.md`) appears;
- after each session, the client's skill directory lists exactly the six managed links, and the profile has no `skills/synced/` or `plugins/synced/` (checked on the file system, not by asking the model);
- for Claude Code, `/skills` shows no `claude.ai sync` group, and a prompt to start the `codebase-scout` subagent on a one-file read runs it, with that subagent type recorded in the transcript under `.workflow/profile/.claude/projects/`;
- for Codex, `/skills` lists the lifecycle skills and no account skill.

Run on 2026-12-27 and 2026-12-28 with an adopter clone built from `480ef66`:

| Client      | Version           | Result                                                                                                                                                                    |
| ----------- | ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Claude Code | 2.1.358           | Superseded: the checks above passed as author and reviewer, but the transcripts offered the account's claude.ai connector tools and the `mcp__claude-artifacts__*` tools. |
| Codex       | 0.180.0, Homebrew | FAIL: the sessions offered 19 skills from plugins of the signed-in account (such as `google-drive:google-docs`) and the account's app tools (`mcp__codex_apps__*`).       |

For both clients the control session in the ordinary profile saw its sentinel, no isolated session saw one, and the file system check passed after each isolated session. The maintainer saw no account skill in Codex's `/skills`, and both Codex sessions answered that they had none, but their records list the plugin skills among those offered to the model. A model's account of its own tools is therefore no evidence, and round 4 reads the session records instead. The Codex binary bundled in the VS Code extension could not start the reviewer session (see the Codex client note in [start a session](#start-a-session)), so only the Homebrew run counts for Codex.

**Round 4**, on [account isolation](#account-isolation), for Claude Code and Codex, run by the maintainer from a plain terminal in a fresh adopter clone built from the branch head (`install` writes `settings.json` and `config.toml` only when absent). `templates/public-release/certify_sessions.py`, run with Python 3.11 or later from a checkout of `samata-ml/workflow`, decides each result from the session records, not from answers. Each subcommand prints `PASS` or `FAIL` per result and a final `PASS` or `FAIL`, and exits `0` only when everything passes:

- `certify_sessions.py codex-probe --codex /opt/homebrew/bin/codex --directory <new directory>` signs in once in a throwaway `CODEX_HOME` and compares sessions: run A with the feature switches, control runs B1 to B3 without them (one must offer both a plugin skill and an app tool and fill `plugins/cache/`, or the probe is inconclusive and fails), and run C with the switches and the filled cache. A and C must offer no plugin skill or app tool. It signs out at the end; delete the directory afterwards.
- `certify_sessions.py sentinels add` and `sentinels remove` place and remove the five real-home sentinels (skill, agents skill, agent, command and user `CLAUDE.md`), all named `zz-sentinel`.
- `certify_sessions.py check --clone <clone> --client <client> --since <UTC time> --skills <locked skills> [--subagent codebase-scout]` reads every record of that client in the profile that started since then. A record fails on a missing skill listing, a skill whose name has a `:` (plugin or account skill), a Codex skill from `plugins/` or one that is neither locked nor a Codex system skill, a missing locked skill, a Codex app tool (`mcp__codex_apps__*`) or plugin install tool, a claude.ai connector (`mcp__claude_ai_*`, `claude.ai …`), the Artifact tool (`mcp__claude-artifacts__*`), any other MCP server except the built-in `easel` (reported as `info`), the text `zz-sentinel`, and, with `--subagent`, no recorded run of that subagent. Codex records also get the project configuration rule at their own working directory. It then runs the launch check's on-disk part for that client.

Round 4 passes when the probe passes and, for Claude Code author, Claude Code reviewer, Codex author and Codex reviewer, each session starts through `session --client <client>` while the sentinels are present, replies, and `check` passes for it (Claude Code with `--subagent codebase-scout`, after a prompt that runs that subagent on a one-file read).

Run on 2026-12-28 with an adopter clone built from `56b7e62`:

| Client      | Version           | Result                                                                                                                                                                                                                                                                                         |
| ----------- | ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Claude Code | 2.1.358           | PASS as author and reviewer: no connector, Artifact tool, account skill or sentinel in either transcript; the `codebase-scout` run was recorded; only the built-in `easel` was reported.                                                                                                       |
| Codex       | 0.180.0, Homebrew | FAIL: in the probe, run C (switches on, cache filled) offered the 19 cached plugin skills but no app tool. The author session's own record passed, but during it the client filled `plugins/cache/`, so the launch check refused the reviewer session and the author session's `check` failed. |

**Round 5**, for Codex only, on the `features.plugins` switch. Claude Code's launch is unchanged from round 4, so it stands. In a fresh adopter clone built from the branch head: the probe; the sentinels added; a Codex author session, then a Codex reviewer session, each followed after it ends by `check --client codex` since its start; the sentinels removed. Round 5 passes when the probe passes and both sessions start, reply and pass `check`. The reviewer session can only start if the author session left `plugins/cache/` empty, so a pass also shows that the interactive client no longer fills the cache.

Run by the maintainer on 2026-12-28 with an adopter clone built from `2970e3e`:

| Client | Version           | Result                                                                                                                                                                                                                                                                             |
| ------ | ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Codex  | 0.180.0, Homebrew | PASS as author and reviewer. In the probe, runs A and C offered no plugin skill or app tool, and control B3, with a filled cache, offered 19 plugin skills and 11 app tools. Each session replied and passed `check`, including its launch check, and left `plugins/cache/` empty. |

With Claude Code's round 4 pass and this one, Claude Code 2.1.358 and Codex 0.180.0 (Homebrew CLI) are certified as author and reviewer. Antigravity is unsupported.

## 2. `package.json` scripts and test baseline

Add the scripts in the template's "Adoption" block (`plans:*`, `plans:baseline` and `git:*`) to the consumer's existing `package.json`, and follow that block's `plans:baseline` composition rules. `skills:test` belongs to `agent-workflow` only, so do not copy it.

After the workflow revision containing inherited-commit support is separately published and adopted, use the existing `plans:close` wrapper and the [inherited-commit procedure](WORKFLOW.md#inherited-commits) for each exact candidate. Consumer plan closure and integration remain separate approvals; adopting the workflow does not close or integrate a consumer plan.

Add `/.agent-workflow/` to `.gitignore` before enabling the plan writers. Each worktree uses this directory for its lock and recovery journal.

Add `.claude/worktrees/` and `.worktrees/` to `.gitignore` so formatters and test runners in the primary checkout do not scan session worktrees.

## 3. Permissions

Apply the role-specific command matrix and the repository's Verification Commands. `plans:review amend` is maintainer-only; pinned refresh and publication need separate approval for each exact invocation. Any command hook or allowlist in the consumer must reflect those boundaries, or agents may stop at prompts or fail mid-task.

## 4. Pending upstream requests

The maintainer verifies the real checkout separately from the disposable fixture. The [synthetic intake tests](../global-skills/create-plan/scripts/test_pending_intake.py) covers the legacy protocol and Git races. Use the current records verification for v2.

1. Prepare the receiving repository first. Register `plans:records` to run the installed `create-plan/scripts/plan_records.py` from the same skill root as `plans:check`, and add the worktree-local ignore rule before using its writers. Commit `/specification/requests/.pending/` in the receiver’s `.gitignore`. Document the inbox, both receipt paths and the primary `main` holder in the tracked `specification/requests/README.md`.
2. Create the inbox in the receiver’s primary checkout. Verify from a linked worktree that the first `git worktree list --porcelain` entry is that primary and that it holds `refs/heads/main`. Check `git check-ignore -v -- <pending-path>` in the primary for a matching file and for the actual submitted basename. Check `git check-attr merge -- <request-path>` for the body, permanent receipt and archive paths. Confirm the effective configuration and hooks preserve standard text merge behaviour so a conflict cannot substitute another session’s decision. Verify the inbox is accessible with no symlinked components below the primary.
3. Before activation, inspect untracked legacy request bodies still at their final paths. Check the date, slug, file type, UTF-8 body, real `open` status, metadata and template sections. Confirm the canonical, receipt and archive paths are unused and have no history on `main`. Move eligible files into the ignored inbox without overwriting or relabelling them. Preserve both originals if the queued basename collides and resolve that basename before pickup. Leave tracked bodies in place.
4. Install the matching shared skill and prepare the receiver’s intake rules before enabling producer submission. Verify tracked-open pickup and pending import for legacy and v2 using the exact candidate revision. Exercise v2 with the receiver marker in the isolated validation checkout. Verify decision creation, both receipt paths, archive link resolution and collision or history refusal. Finish in-flight sessions before enabling v2 in the receiver’s primary checkout by adding the single `<!-- request-intake-format: 2 -->` marker to its tracked README. Then enable producers to emit `<!-- request-body-format: 2 -->`, distinct Q identifiers and links to `specification/requests/receipts/<basename>`. Keep previously submitted bodies in their original format, including pending legacy submissions that arrive after cutover.
5. Verify each producer’s registered absolute primary path from a nested worktree before enabling its create-only submission. Once the shared skill and both boundary rules are active, the receiver records the decision through `bun run plans:records request-decide` in its own session. It stages the body and any separate receipt with the plan and index for a planned decision. A decline records the body and any separate receipt with its reason. Verify the landed decision on `main`. The legacy URL survives archival through a compatibility receipt, and v2 retains its permanent receipt at the dedicated path. Leave ignored originals for optional maintainer cleanup after verification.

## 5. Backlog and migration evidence

For the one-time tidy, run `bun run plans:records inventory` in each owning checkout. Review the pinned candidates alongside known limitation sections and assign each a disposition. Keep a migration ledger with the inspected revision, each source and its decision. Move agreed deferred work into the local backlog with stable sources. A mixed human entry keeps its actionable decision and links to the separate deferred item. Review the dry-run reconciliation output before applying it. Record the verified migration commit and classification counts, including a zero for any class with no candidates.

During a staged adoption, use a project-local `AGENT_WORKFLOW_SKILLS` setting to select the audited candidate's `global-skills` directory. Keep that setting local to the validation worktree. The normal default is the installed skills directory. Register a repository `verify` script using its existing applicable checks before adopting recorded task verification.

## 6. Closure upgrade and installation parity

The workflow repository's `plan-amendments-and-closure-links` upgrade starts with the old gates at its approved revision. Execute and verify T1–T6 from its own branch-local wrappers; the independent closer uses that tested branch to close the old-stamped plan and commits the archive and any receipt. Do not install these skills or use them in consumers early. Record the branch commit and resolved wrapper script paths as pre-integration evidence.

From the clean closure session, obtain maintainer approval for the exact pinned publication command in `WORKFLOW.md`, including both full object IDs and the actual primary/unheld holder mode. If main advanced before this first publication, the named upgrade's clean session at its independently closed pinned tip may use its verified branch-local `--refresh-from-main` wrapper as the bootstrap exception. Recheck pins and holder topology, obtain fresh approval, and sync the unchanged-commit fast-forward before retrying publication. Coordinate the exclusive interval against other Git and worktree operations; the common lock covers cooperating wrappers only.

After integration, compare the integrated archive, index, receipt where present, and approved evidence with the closed plan tip. The maintainer deploys the integrated version separately. From the integrated checkout run `bun run skills:test`, and record the actual skill roots and resolved wrapper scripts. The disposable consumer fixture must exercise `plans:close check`, `plans:close close`, `plans:check` and `plans:review check` through those deployed scripts, then trace the documented review-codebase inventory on its generated receipt. Record the result separately from the branch-local fixture. Do not describe pre-integration staged scripts as the deployed installation.

For an older divergent plan in the workflow repository, use the integrated main-based wrapper to refresh that branch with fresh pins and per-invocation approval before resuming it. Consumer repositories whose package scripts delegate to the installed skills use their own isolated plan session and usual closure; they do not refresh a workflow-repository branch. Adopt the updated closure skill and its matching scripts through the standard integrated installation, and verify the installed wrappers before relying on section projection. Eligible tracked active citing plans with a neutral v2 approval and verified HEAD and index preimages can have proved section paths projected to the canonical archive. Other protected fragments need an owner decision; whole-document links can retain the validated old-path receipt. Audit the closure commit and parent for the original destination, path-only change, unchanged fragment and heading, and target move. Outside-checkout targets are not read, and a genuine wording correction is handed to the maintainer's `plans:review amend` command in `WORKFLOW.md`.

## 7. Maintainer-authorised standalone fixes

After this feature is independently verified and integrated, the maintainer deploys the matching `verify-implementation` skill and its closure scripts separately. Before using it in a consumer, verify that consumer's `plans:close` wrapper resolves to the deployed candidate, and exercise `authorize-fix`, independently reviewed `attest-fix`, normal closure and rejection of an extra unrecorded fix in a disposable Git fixture with that consumer's actual hooks. Verify canonical `.record` and `.attestation` bytes and mode after committing: custom hooks that alter them make the evidence invalid. Keep the two-review limit and request-disposition attestation unchanged.

The exact pinned maintainer command and independent-verifier sequence are in [the maintainer workflow](WORKFLOW.md#maintainer-authorised-standalone-fixes). Existing consumers and plans without standalone-fix records need no migration. Deploying or using the candidate in a real consumer is separate from implementing it here; do not change linked skills or a consumer checkout early.

## Public issue intake adoption

Each public repository adopts [public issue intake](WORKFLOW.md#public-issue-intake) at its own migration, as a separate owner-approved change. The prerequisites are the [community health templates](../specification/plans/archive/community-health-templates.md) and the [governance repository pin](../specification/plans/governance-repository-bootstrap.md), cited by path only. Record one row per repository before its migration:

| Repository           | Owner       | Phase | Versioned pin                                         | Verification                                                      | Contributor instructions                                    |
| -------------------- | ----------- | ----- | ----------------------------------------------------- | ----------------------------------------------------------------- | ----------------------------------------------------------- |
| `samata-ml/workflow` | `samata-ml` | 1     | the published workflow release tag and commit         | `bun run verify`, `bun run release:scan`, `bun run github:verify` | contribution guide and issue forms from the community files |
| `samata-ml/web-ml`   | `samata-ml` | 1     | the workflow release tag and commit it installs       | its `verify` script and the pull request checks                   | the same community files, with its own scope statement      |
| `samata-ml/app`      | `samata-ml` | 2     | the workflow release tag and governance pin it adopts | its `verify` script and the pull request checks                   | the same community files, with its own scope statement      |
| datasets repository  | `samata-ml` | 2     | the workflow release tag and governance pin it adopts | its metadata validator and the pull request checks                | the same community files, with its own scope statement      |

Then the maintainer completes these steps in order for that repository. The agent applies no setting and posts nothing.

1. Create the labels from _Labels and keys_ and the `V1` and `post-V1` milestones.
2. Enable organisation Discussions with an `Ideas` category, and record the source repository chosen in `specification/HUMAN.md`.
3. Create the private organisation Project with the fields `Kind`, `Owner` and `Release`.
4. Write the migration ledger in the legacy private checkout, never in a public repository. Its schema, checker and a synthetic fixture are `templates/public-release/migration_ledger.py` and `templates/public-release/fixtures/migration/`.
5. Run `python3 templates/public-release/migration_ledger.py check <ledger> --root <owner>/<repo>=<checkout> [--root ...]` there, with one `--root` for each source repository the ledger cites.
6. Approve each public text (title and body) for disclosure.
7. Capture existing issues with `gh issue list --repo <owner>/<repo> --state all --limit 10000 --json number,url,body` for each owning repository (without `--limit`, `gh` returns only the 30 most recent issues and an older keyed issue would be missed), concatenate the outputs into one JSON array, and run `python3 templates/public-release/migration_ledger.py plan <ledger> --existing <issues.json>`.
8. Create the issues by hand until [work-item-commands.md](../specification/plans/work-item-commands.md) lands, following `create` lines and reusing `reuse` lines.
9. Record each new URL in its ledger record.
10. Add the pointer sentences to `BACKLOG.md` and `HUMAN.md` as [Frozen files and the migration switch](WORKFLOW.md#public-issue-intake) quotes them.
11. Run `check` again.

## Script verification adoption

Adopt after the hub standard and matching tools are independently closed and published at one immutable revision. Each repository owner reviews a separate change, records the previous and new hub pins, governance pin where applicable, applicable requirement IDs and local exceptions, exact public successor issue or PR and revision, plan status and progress, local full check, CI run link and rollback. Invalidate a `ready` approval before normative changes and obtain fresh independent review; started or closed work follows the applicable re-review or a new owning issue. Roll back the adoption commit or pin and rerun the former full gate. The examples in `templates/script-verification/` are synthetic and do not approve adoption.

For the library profile, review CLI forwarding and exits, native/toolchain cache identity and stale outputs, registration before first use, one build and pack, installed-tarball consumers, source checks, and distinct benchmark, cancellation and worker isolation evidence. Keep release operations with the authorised owner. For the app profile, first register the root `verify` command and command hooks; then review CLI compatibility, partial-output refusal, producer revision, probe mode and digests, deletion and stale-index cases, project-reference boundaries and duplicate checks. Treat probe and deployment builds as distinct unless their modes are proven equivalent. Preserve accessibility, content, blocking/advisory, telemetry, crawler and deployment contracts.

The root receipt enforces the manifest root list only. For each external check record its ID, owner, exact command or procedure, Git revision, input and artefact identity, scope, mode, outcome and durable log or run link. Implementers withhold completion for missing, stale, failed or wrong-mode evidence. Independent auditors verify those observations and reject acceptance or closure with review fixes when they are inadequate. Nonempty prose is not machine-authenticated evidence.

V1 owns the reusable CI workflow and the container owns tool provisioning. The owning CI review pins immutable actions and inputs, runs read-only fork checks without secrets or local sibling dependencies, and retains exact commit, check IDs, argv, scope/mode, tool and artefact digests, result and run link. Publishing, workflow activation and consumer approval remain separate owner decisions.

## Dev Container adoption

Container setup is optional and separate from the steps above. Start from the starters and follow the checklist in [Adopting in another repository](dev-containers.md#adopting-in-another-repository). Each repository keeps its own verification and lands its own configuration.

Commit the installer copy and lock as in [Clone-local workflow install](#clone-local-workflow-install). Container setup then installs the workflow automatically on local `main` ([trust rule](dev-containers.md#workflow-install-during-setup)). To roll back, revert the source, bundle and image pins together in one commit and rebuild.

## Community files

Each public repository vendors the community file set from `templates/community/`, fills every `{{UPPER_SNAKE}}` placeholder and checks the result with `python3 templates/community/check_community.py <root> --adopted`. The organisation defaults under `org-defaults/` go to the `samata-ml/.github` repository once the maintainer creates it.

| File                                             | Owner           | Delivery                                              |
| ------------------------------------------------ | --------------- | ----------------------------------------------------- |
| `CONTRIBUTING.md`                                | each repository | Vendored                                              |
| `FORKS.md`                                       | each repository | Vendored                                              |
| `SECURITY.md`                                    | each repository | Vendored (an organisation default covers other cases) |
| `CODE_OF_CONDUCT.md`                             | governance      | Vendored (an organisation default covers other cases) |
| `.github/PULL_REQUEST_TEMPLATE.md`               | each repository | Vendored with that repository's check names           |
| `.github/ISSUE_TEMPLATE/`                        | each repository | Vendored once the intake labels and Discussions exist |
| `org-defaults/SECURITY.md`, `CODE_OF_CONDUCT.md` | governance      | Organisation default in `samata-ml/.github`           |
| `org-defaults/profile/README.md`                 | hub             | Organisation default in `samata-ml/.github`           |

The owner of a file is the repository whose maintainers fill and keep it: governance, hub, library, datasets or app.
