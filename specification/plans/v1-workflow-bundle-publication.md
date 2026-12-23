# V1 workflow bundle and container publication handoff

**Status:** ready-for-review | **Updated:** 2026-12-23T10:27:57Z
**Authors:** Codex (GPT-6), Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-18T11:32:33Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/v1-workflow-bundle-publication.md](history/v1-workflow-bundle-publication.md)

## Goal

**Current behaviour:** `samata-ml/workflow` has no publication workflow, bundle, release manifest or adopter lock. `.github/workflows/` holds only `verify.yml` and `static-checks.yml`, and `templates/github/lint_workflows.py` allows only `read` and `none` permissions in every workflow. Sessions in this clone get skills from `scripts/dev/profile-skills.py`, which links `global-skills/` into a `HOME` profile ([isolated session profile](../../docs/isolated-session-profile.md)). An adopting repository has no way to install a reviewed workflow revision locally. The [Dev Container migration](dev-container-migration.md) is `draft`; its base recipe, starters and container workflow do not exist yet.

**Target behaviour:** A protected, maintainer-approved job publishes a workflow bundle built from one reviewed `main` commit as a GitHub release with a SHA-256 manifest and a GitHub artifact attestation. An adopter commits `scripts/dev/workflow.lock.json` and runs one installer that downloads, verifies and installs the selected skills into an ignored `.workflow/` directory in its clone, then launches author or reviewer sessions with `HOME` set to the clone-local profile. Rollback is a revert of the lock followed by the same install. Once the Dev Container migration has archived, a later release adds a signed two-architecture image to the manifest and the lock.

**Why:** Adopters can use a standalone clone and verify an update or rollback without home installs. In phase 1 of the V1 cut the clone-local install also keeps `samata-ml/workflow` and `samata-ml/web-ml` sessions off the legacy hub's global skill links, so it must work before the `web-ml` cut.

## Scope

**In scope**

- The protected publication workflow, deterministic bundle assembly, release manifest, attestation and its credential-free verification (T1).
- The adopter lock, the clone-local installer, the reviewer workspace guard, repeat install and rollback (T2).
- Publishing and signing the two-architecture image and adding the joint image pin, after the Dev Container migration has archived (T3).

**Out of scope**

- The Dev Container base recipe, toolchain lock, contributor configuration, starters (`templates/devcontainer/`), `scripts/dev/post-create` and the read-only container workflow. The migration owns them; T3 consumes its archived outputs unchanged.
- The first live publication, the protected environment's repository settings and adopter roll-out. The maintainer configures the environment; the V1 cut ([sibling cuts](v1-sibling-cuts.md) phase 1) performs the first real release after this plan's branch is merged.
- The governance summary pin. It is a separate `governance.lock.json` defined by [governance bootstrap](governance-repository-bootstrap.md) and adopted in phase 2 by [sibling cuts](v1-sibling-cuts.md). The workflow manifest and lock never carry it.
- Desktop SSH, unattended workers, global legacy retirement, and replacing `scripts/dev/profile-skills.py` in this hub clone (the hub keeps it; the installer serves adopters).

**Constraints and invariants**

- The bundle release (T1, T2) does not wait for the Dev Container. The image release (T3) starts only when `dev-container-migration.md` is `archived`.
- Only the `publish` job holds write permissions, and only inside the protected `release` environment. No secret other than the job's own `GITHUB_TOKEN` and OIDC token. No privileged credential reaches pull request, fork or candidate jobs.
- Installing and verifying need no credentials, no host-home path and no sibling checkout. The installer writes only inside the adopter clone's `.workflow/` directory.
- A lock without a signer is invalid. There is no unsigned or skip-verification mode in the shipped CLI.
- The shipped reviewer session never starts while the workspace's agent configuration differs from the trusted reference (see Technical decisions).
- Implement in `samata-ml/workflow`, never in the legacy hub.

## Required reading

- [Shared script standards](../../docs/script-standards.md) at commit `0877ab6e4f864a27b2002ae5a0af0f2c8e9a3c85`: SCRIPT-01, 02, 04, 05 and 07 apply (see Codebase context).
- [Isolated session profile](../../docs/isolated-session-profile.md) §Recipe and §Supported clients — the profile layout the installer reproduces.
- `templates/public-release/export_snapshot.py` — reviewed-commit export with per-file SHA-256, reused for bundle input.
- `templates/github/lint_workflows.py` — workflow rules the publish workflow must satisfy or extend.
- [Dev Container migration](dev-container-migration.md) §Interfaces and behaviour (Public release boundary) — T3 only.

## Codebase context

- **Relevant implementation:** `templates/public-release/` holds the release tooling (`export_snapshot.py`, `rehearse_export.py`, `scan_root.py`) and its tests; `run_release_tests.py` discovers every `test_*.py` beside it and fails on zero tests. `scripts/dev/profile-skills.py` links each `global-skills/<name>` with a `SKILL.md` into `$HOME/.agents/skills`, `$HOME/.claude/skills` and `$HOME/.gemini/config/skills`, and `subagents/codebase-scout.md` into `$HOME/.claude/agents/`; it refuses a relative `HOME` or the real account home. It does not touch `.mcp.json`, `.claude/settings.json` or hooks.
- **Workflows:** `.github/workflows/verify.yml` (`bun run verify`, `contents: read`) and `static-checks.yml` (`workflow_call`: unicode, pins, zizmor, DCO). `lint_workflows.py` rejects `pull_request_target`, `workflow_run`, self-hosted runners, unpinned `uses:` and any permission other than `read` or `none`; `templates/github/test_lint_workflows.py` asserts every workflow under `.github/workflows/` lints clean.
- **Agent configuration in this repository:** `.claude/settings.json` holds the sandbox and deny policy. There is no `.mcp.json`, `.codex/` or `.gemini/` at the root. Supported clients are Claude Code, Codex and Antigravity, all located through `HOME`.
- **Tests and commands:** `bun run release:test` (inside `bun run verify`) runs `templates/public-release/test_*.py`; `bun run github:test` runs `templates/github/test_*.py`; `bun run skills:test`; `bun run plans:check`. There is no `bootstrap.sh` and no top-level `tests/` directory in this repository.
- **Script standards:** SCRIPT-01 (Python 3 standard library; cosign pinned by version and per-platform SHA-256 in the lock), SCRIPT-02 (installer CLI arguments, exit codes, stdout/stderr), SCRIPT-04 (bundle manifest with producer commit and per-file digests, consumer verification), SCRIPT-05 (download and cosign timeouts, staged directory promotion, temp clean-up), SCRIPT-07 (publish isolated from fork lane, checksum and attestation rejection). SCRIPT-03 is not applicable: no scoped selector is added. SCRIPT-06 is not applicable: no repeated check is introduced.
- **Web guidance and visual reference:** N/A — repository tooling and release documentation only.
- **Domain skills:** None.
- **Assumptions requiring verification:** cosign verifies a GitHub artifact attestation bundle offline from the release asset (`cosign verify-blob-attestation --bundle <file> --new-bundle-format --certificate-identity <id> --certificate-oidc-issuer https://token.actions.githubusercontent.com --type slsaprovenance1 <blob>`). T1 confirms the exact flags for the pinned cosign version against the cosign and GitHub documentation and records them; if it cannot verify the bundle, T1 stops and escalates.

## Technical decisions

| Decision         | Chosen approach and rationale                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Rejected alternative / trade-off                                                                                                                                   |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Bundle host      | A GitHub release on `samata-ml/workflow` tagged `workflow-bundle-<first 12 hex of commit>`, with assets `workflow-bundle.tar.gz`, `workflow-bundle.tar.gz.sigstore.json` and `release-manifest.json`. Anonymous HTTPS download works for a public repository.                                                                                                                                                                                                                                                                                                     | An OCI artefact for the bundle would need an OCI client in every adopter before the image exists.                                                                  |
| Publication      | `.github/workflows/publish-workflow.yml`, triggered only by `workflow_dispatch` and refused unless `github.ref` is `refs/heads/main`. Job `build` (`contents: read`) exports `github.sha`, scans and assembles the bundle and manifest. Job `publish` (`needs: build`, `environment: release`, `contents: write`, `id-token: write`, `attestations: write`) attests the tarball with `actions/attest-build-provenance` and creates the release with `gh release create`. All actions pinned to full SHAs. The image is `ghcr.io/samata-ml/workflow-devcontainer`. | A tag-push trigger lets anyone with push rights publish without environment approval; floating tags make review and rollback ambiguous.                            |
| Integrity        | The installer checks the tarball SHA-256 against the lock first, then verifies the attestation with cosign against the lock's signer identity and issuer, then checks every extracted file against the bundle manifest. The signer is mandatory. Tests inject a fake verifier through a Python function parameter, never through a CLI flag.                                                                                                                                                                                                                      | `gh attestation verify` needs an authenticated `gh`; a digest alone proves bytes, not the builder.                                                                 |
| Verifier tool    | cosign, version and per-platform URL and SHA-256 pinned in the lock (`linux-amd64`, `linux-arm64`, `darwin-amd64`, `darwin-arm64`), downloaded into `.workflow/tools/` and checked before use. The same tool verifies the image signature in T3.                                                                                                                                                                                                                                                                                                                  | A home or system install breaks the no-home-install goal; sigstore-python would need a virtual environment and its dependency tree.                                |
| Install location | `.workflow/` at the adopter's clone root, which the adopter ignores in its tracked `.gitignore`. The installer refuses to run unless `git check-ignore -q .workflow/` succeeds. `bundle/<commit>/` holds extracted content, `profile/` is the session `HOME`, `tools/` holds cosign, `state.json` records the installed commit.                                                                                                                                                                                                                                   | Writing into the clone's `.claude/` would mix managed files with the adopter's tracked policy.                                                                     |
| Workspace trust  | `install_workflow.py session --role reviewer` refuses to start unless every agent-configuration path is identical between the workspace (tracked, untracked and ignored files) and the trusted ref (default local `main`): `.mcp.json`, `.claude/`, `.codex/`, `.gemini/`, `.githooks/`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`. Fork changes to those paths are reviewed as diff data. `--role author` performs no such check, because authoring runs only on maintainer branches. The check is client-independent because it controls what is on disk.           | Per-client flags (for example Claude Code's setting sources) differ by client, cannot cover instruction files, and would drop the repository's own sandbox policy. |
| Release order    | T1 and T2 ship the bundle with an image-less lock. T3 adds the image index digest and signature to a later release manifest and the lock.                                                                                                                                                                                                                                                                                                                                                                                                                         | Holding the bundle for native image builds would hold lane isolation and the `web-ml` cut.                                                                         |

### Interfaces and behaviour

**Bundle.** A gzip tar built from `export_snapshot.py` output for one commit, containing every `global-skills/<name>/` with a `SKILL.md`, `subagents/codebase-scout.md`, `bundle-manifest.json` and, from T2, `templates/public-release/install_workflow.py`. Entries are sorted, regular files and directories only, owner `0:0`, modes `0644` or `0755`, mtime the commit time, gzip header mtime `0`, so two builds of one commit are byte-identical. `bundle-manifest.json`: `{"version": 1, "repository": "samata-ml/workflow", "commit": "<40 hex>", "files": [{"path": "...", "sha256": "...", "mode": "0644"}]}` sorted by path.

**Release manifest** (`release-manifest.json`): `version` `1`, `repository`, `commit`, `bundle` (`asset`, `sha256`, `attestationAsset`), `signer` (`identity` `https://github.com/samata-ml/workflow/.github/workflows/publish-workflow.yml@refs/heads/main`, `issuer` `https://token.actions.githubusercontent.com`), and, from T3 only, `image` (`reference`, `digest`).

**Lock** (`scripts/dev/workflow.lock.json` in the adopter): exactly `version` (`1`), `repository` (`samata-ml/workflow`), `commit` (40 lowercase hex), `bundle` (`url`, `sha256`, `attestationUrl`), `signer` (`identity`, `issuer`), `verifier` (`tool` `cosign`, `version`, `platforms` mapping each of the four platform keys to `url` and `sha256`), `skills` (non-empty sorted list of skill names), and optional `image` (`reference`, `digest` `sha256:<64 hex>`). `bundle.url` and `bundle.attestationUrl` must be `https://github.com/samata-ml/workflow/releases/download/workflow-bundle-<first 12 hex of commit>/` followed by the asset name. Unknown keys, missing required keys, a URL that does not match that form, or an unknown skill fail with exit `2` before any network access.

**Installer CLI** (`install_workflow.py`, Python 3 standard library; adopters copy it to `scripts/dev/install-workflow.py`):

- `install [--lock <path>]`: download (30 s connect, 300 s total timeout per file) to a temp directory; compare SHA-256; fetch the pinned cosign and check its SHA-256; run cosign (120 s timeout); extract to `.workflow/bundle/<commit>.staging/` rejecting absolute paths, `..`, links, devices, duplicates, entries absent from the manifest and digest or mode mismatches; rename to `.workflow/bundle/<commit>/`; replace only the managed links in `.workflow/profile/` (the same four locations as `profile-skills.py`), refusing to overwrite a non-link file there; write `state.json` atomically; keep the previous bundle directory and prune older ones. Any failure leaves the previous install and every unrelated file in `.workflow/profile/` (client sign-in state, history) intact.
- `verify [--lock <path>]`: the same checks without installing.
- `session --role author|reviewer [--trusted-ref <ref>] -- <client command...>`: checks the install matches the lock, runs the reviewer guard for `reviewer`, then executes the client with `HOME` set to `.workflow/profile`.
- Exit `0` success, `1` verification or guard failure, `2` usage or lock-format error. Diagnostics on stderr; `verify` prints one JSON result object on stdout.

**Rollback.** Reverting the lock commit and running `install` restores the previous bundle and, from T3, the previous image pin, because both live in one file.

## Specification changes

- [ ] `specification/README.md` links the public artefact pins (`docs/workflow-release.md`, created by T1) and the standalone clone-local install ([consumer adoption](../../docs/consumer-adoption.md)).

## Implementation tasks

### T1 — Assemble, attest and verify the bundle release

- **Depends on:** None
- **Risk:** needs care — bundle integrity and credential isolation
- **Likely files:** `.github/workflows/publish-workflow.yml`, `templates/public-release/build_bundle.py`, `templates/public-release/test_build_bundle.py`, `templates/public-release/test_publish_workflow.py`, `templates/github/lint_workflows.py`, `templates/github/test_lint_workflows.py`, `docs/workflow-release.md`
- **Must not touch:** `devcontainer/`, `.devcontainer/`, `templates/devcontainer/`, `scripts/dev/post-create`, `.github/workflows/devcontainer.yml`, `.github/workflows/verify.yml`, `specification/plans/archive/`, `specification/requests/` — owned by the Dev Container migration or outside this plan
- **Implementation:** Add `build_bundle.py` producing the bundle and both manifests as specified, reusing `export_snapshot.py` and running `scan_root.py` over the export before packing. Add the publish workflow as specified. Extend `lint_workflows.py` with one narrow exception: write permissions (`contents: write`, `id-token: write`, `attestations: write`, and in T3 `packages: write`) are allowed only in a job that declares `environment: release`, in a workflow whose sole trigger is `workflow_dispatch`; every other rule still applies. Confirm and record the cosign flags (see Assumptions). Write `docs/workflow-release.md`: the maintainer's one-time `release` environment setup (required reviewer, `main` only), the release checklist, how to confirm an anonymous download and attestation from a credential-free shell, and the distinction between this plan's fixtures and the first live release owned by the V1 cut.
- **Acceptance criteria:**
  - [ ] Building the same fixture commit twice gives byte-identical tarballs; the manifests record that commit and the tarball SHA-256.
  - [ ] Fixture inputs with a symlink, a file outside the bundle set, or a `scan_root.py` finding fail the build with exit `1`.
  - [ ] `test_publish_workflow.py` shows the publish workflow has only `workflow_dispatch`, a `main`-only guard, write permissions only in the `release`-environment job, pinned actions, and lints clean.
  - [ ] Lint fixtures: write permissions in a job without `environment: release`, or in a workflow with a `push` or `pull_request` trigger, still fail.
  - [ ] `docs/workflow-release.md` records the confirmed cosign command and version.
- **Verification:** `bun run release:test`, `bun run github:test`, `bun run verify`, `bun run plans:check`.
- **Progress:** [ ] Not started

### T2 — Install, guard and roll back the reviewed workflow in an ordinary clone

- **Depends on:** T1
- **Risk:** needs care — workspace integrity and agent-configuration trust
- **Likely files:** `templates/public-release/install_workflow.py`, `templates/public-release/test_install_workflow.py`, `templates/public-release/build_bundle.py`, `templates/public-release/test_build_bundle.py`, `templates/public-release/workflow.lock.example.json`, `docs/consumer-adoption.md`, `docs/isolated-session-profile.md`, `specification/README.md`
- **Must not touch:** `scripts/dev/profile-skills.py`, `devcontainer/`, `.devcontainer/`, `templates/devcontainer/`, `scripts/dev/post-create`, `specification/plans/archive/`, `specification/requests/` — the hub keeps its own profile recipe; container files belong to the migration
- **Implementation:** Implement the installer CLI, lock validation and reviewer guard as specified, with an injectable verifier and downloader for hermetic tests (local file URLs and a bundle built by `build_bundle.py` in a temporary repository). Add the installer to the bundle set in `build_bundle.py`. Add an example lock. Add a "Clone-local workflow install" section to `docs/consumer-adoption.md` (ignore entry, lock, install, session launch for each supported client, rollback, required hosts: `github.com`, the release asset host and the Sigstore TUF host). Update `docs/isolated-session-profile.md` §After the clone-local install to say that adopters use the installer and this hub keeps `profile-skills.py`. Apply the Specification change.
- **Acceptance criteria:**
  - [ ] From a temporary clone with an empty temporary `HOME`, `install` produces a `.workflow/profile/` whose skill links have the same relative layout as `profile-skills.py` output and resolve into `.workflow/bundle/<commit>/`, never outside the clone; no network credential or environment token is read.
  - [ ] Checksum mismatch, failed attestation, wrong signer identity, a lock without `signer`, an unknown lock key, and archives with `..`, absolute, symlink or unlisted entries each fail before any change to `.workflow/profile/` or `state.json`.
  - [ ] Repeat `install` is idempotent; switching the lock to another commit and back (rollback) restores the earlier links and preserves an unrelated file in `.workflow/profile/` and the clone's commits, index and working tree.
  - [ ] `session --role reviewer` refuses (exit `1`, path named on stderr) when the workspace adds a `.mcp.json`, changes `.claude/settings.json`, adds an untracked `.claude/settings.local.json`, or changes `.githooks/pre-commit` relative to the trusted ref, and starts the client with `HOME` set to the profile when they match. `--role author` starts in the same hostile workspace.
  - [ ] `install` refuses when `.workflow/` is not ignored. A lock without `image` installs and rolls back normally, and adding an `image` entry changes no installed file.
- **Verification:** `bun run release:test`, `bun run skills:test`, `bun run verify`, `bun run plans:check`.
- **Progress:** [ ] Not started

### T3 — Publish the signed two-architecture image and the joint pin

- **Depends on:** T2
- **Risk:** needs care — native multi-architecture build and image signing
- **Likely files:** `.github/workflows/publish-workflow.yml`, `templates/public-release/build_bundle.py`, `templates/public-release/install_workflow.py`, `templates/public-release/test_publish_workflow.py`, `templates/public-release/test_install_workflow.py`, `templates/public-release/workflow.lock.example.json`, `docs/workflow-release.md`, `docs/consumer-adoption.md`
- **Must not touch:** `devcontainer/`, `.devcontainer/`, `templates/devcontainer/`, `scripts/dev/post-create`, `.github/workflows/devcontainer.yml`, `specification/plans/archive/`, `specification/requests/` — consumed unchanged from the archived migration
- **Implementation:** Start only when `specification/plans/dev-container-migration.md` is `archived`; until then record an escalation and leave T3 pending. Add `build-image` jobs on hosted native `ubuntu-24.04` (amd64) and `ubuntu-24.04-arm` (arm64) runners building `devcontainer/base/` with the migration's recipe, then a job in the `release` environment with `packages: write` and `id-token: write` that creates one OCI index at `ghcr.io/samata-ml/workflow-devcontainer`, signs it keylessly with the pinned cosign, and records `image` in the release manifest. Extend `install_workflow.py verify` to check, when the lock has `image`, the index digest, both platforms and the cosign signature against the lock's signer, anonymously. Document a disposable local registry rehearsal (`registry:2` pinned by digest) in `docs/workflow-release.md`.
- **Acceptance criteria:**
  - [ ] `test_publish_workflow.py` shows the image jobs run on the two native hosted runners and that only the `release`-environment job holds `packages: write`.
  - [ ] Installer fixtures: a lock whose image index lacks one architecture, has a different digest or lacks a valid signature fails `verify`; reverting the lock restores both the bundle and the image pin together.
  - [ ] The disposable registry rehearsal is run once and its commands and resulting index digest are recorded as task evidence.
- **Verification:** `bun run release:test`, `bun run github:test`, `bun run verify`, `bun run plans:check`, and the disposable registry rehearsal in `docs/workflow-release.md`.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, relevant registered commands pass, and evidence is recorded against the exact revision.
- [ ] Specification changes match delivered behaviour. No unintended paths changed.
- [ ] Existing fixtures are reused and focused cases cover the failure modes named in the tasks. Browser accessibility is not affected.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** T3 waits for the Dev Container migration to archive; the plan stays `ready` with T3 pending until then. The bundle release needs only the maintainer's `release` environment setup and approval of the first live run, which the V1 cut performs after this branch merges.
- **Non-blocking:** [Dev Container migration](dev-container-migration.md) still names `ghcr.io/samata-ml/agent-workflow-devcontainer` and says V1 records the governance pin in its manifests. This plan is authoritative on both (`workflow-devcontainer`; governance pin in its own lock). A maintainer wording amendment or the migration's next revision can align it.
- **Non-blocking:** The cosign assumption in Codebase context is confirmed in T1; failure is an escalation, not a silent fallback.

## Escalations

None.

## Review fixes

None.
