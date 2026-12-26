# V1 workflow bundle and container publication handoff

**Status:** ready-for-review | **Updated:** 2026-12-19T23:00:10Z
**Authors:** Codex (GPT-6), Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-18T11:32:33Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/v1-workflow-bundle-publication.md](history/v1-workflow-bundle-publication.md)

## Goal

**Current behaviour:** The Dev Container migration owns recipe, toolchain, stand-alone contributor setup and native/fork fixture evidence. It transfers to `samata-ml/workflow` and has no completed distribution handoff.

**Target behaviour:** The hub publishes a verified workflow bundle bound to a reviewed hub revision and later a verified two-architecture image bound to the same or a later revision. Adopters install the selected public workflow locally from reviewed pins.

**Why:** Adopters can use a standalone clone and verify an update or rollback without home installs. In phase 1 of the V1 cut the clone-local install also keeps `samata-ml/workflow` and `samata-ml/web-ml` sessions off the legacy hub's global skill links, so it must work before the `web-ml` cut.

## Scope

**In scope**

- Protected publication workflow, bundle assembly and digest validation, workspace-local skill/profile installation and adoption manifest.

**Out of scope**

- Reimplementing common image, toolchain/starter or read-only fork CI; desktop SSH, unattended workers, and global legacy retirement.

**Constraints and invariants**

- The bundle release does not wait for the Dev Container. The image release requires the migration's reviewed distribution handoff, built in this repository on hosted native runners. Use accepted evidence and exact revisions.
- No privileged publish credentials in the fork or agent lane. No host-home, sibling mount or global bootstrap.
- The publish job runs in a protected environment that needs maintainer approval and holds the only publish credential.
- A workspace's own agent configuration is untrusted when it comes from a fork. Profiles shipped by the bundle never load project-scoped MCP servers, hooks or settings from the workspace tree.
- Implement in `samata-ml/workflow` after its root cut, never in the legacy hub. Phase 1 publishes without a governance summary pin; phase 2 adds it to the release manifest and adopter locks.

## Required reading

- [Dev Container migration](archive/dev-container-migration.md) and its reviewed distribution handoff. Its handoff gates only the image release. Partial validator work establishes neither a native build nor a verified handoff.
- [Governance bootstrap](governance-repository-bootstrap.md), [PR/CI plan](archive/github-pull-requests-and-ci.md) and V1 cut.

## Codebase context

- The migration owns `devcontainer/base/`, `.devcontainer/`, `.github/workflows/devcontainer.yml` and container contract fixtures. Use a distinct privileged publishing workflow.
- Repository hooks and skills have private/bootstrap entry points. Reuse tests for partial staging and bootstrap, and verify the public workspace-local install from an ordinary clone.
- **Web guidance and visual reference:** N/A — this plan changes repository tooling or release documentation.
- **Domain skills:** None. Sibling owners select skills for their product changes.

## Technical decisions

| Decision        | Chosen approach and rationale                                                                                                                                                                                                                                                                                             | Rejected alternative / trade-off                                                                 |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| Publication     | Use one multi-platform OCI index at `ghcr.io/samata-ml/workflow-devcontainer` and a public SHA-256-verified workflow bundle from the reviewed hub root.                                                                                                                                                                   | Floating tags or unrelated source and bundle revisions would make review and rollback ambiguous. |
| Install         | Use `scripts/dev/workflow.lock.json` at adopters and a clone-local ignored install of selected skills and profiles.                                                                                                                                                                                                       | Global HOME installation would reintroduce the old prerequisites.                                |
| Integrity       | Sign the OCI index keylessly through GitHub's OIDC identity and attach a GitHub artifact attestation to the bundle. The lock records the expected signer identity. The installer verifies the digest first, then the signature or attestation, and fails closed when the lock names a signer and the evidence is missing. | A digest pin proves bytes, not who built them.                                                   |
| Workspace trust | Install only into the managed ignored directory. The author and reviewer profiles ignore project-scoped agent configuration that a PR could supply (`.mcp.json`, workspace hooks, `.claude/`, `.gemini/`, `.codex/`).                                                                                                     | A fork PR could otherwise enable an attacker's MCP server in a reviewer's session.               |
| Release order   | Publish the skills bundle first with a lock that has no image pin. A later release adds the image index, its signature and the image digest to the lock.                                                                                                                                                                  | Holding the bundle for native image builds would hold lane isolation and the `web-ml` cut.       |

### Interfaces and behaviour

A release manifest records the public hub full commit SHA, OCI index digest and bundle SHA-256. The lock names `samata-ml/workflow` and the same immutable values. Until an image is released, the manifest and lock omit the image fields, and a lock with no image pin is valid. Once a release includes an image, both pins move together. Verify the bundle before extracting safe paths to the managed workspace-local directory, reject altered or escaping input, retain unrelated user files, and restore image and bundle pins together. A protected default-branch revision is the only real publish input. Candidate fixtures use a disposable registry. The release manifest also records the signer identity and the attestation reference.

## Specification changes

- [ ] `specification/README.md` links public artifact pins and the standalone workflow install.

## Implementation tasks

### T1 — Assemble and verify the immutable publication set

- **Depends on:** None
- **Risk:** needs care — root identity, bundle integrity and credential isolation
- **Likely files:** `.github/workflows/publish-workflow.yml`, `scripts/dev/`, `tests/`, `docs/devcontainer-release-handoff.md`, `docs/consumer-adoption.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Build and scan the reviewed export (using the migration inputs when the image is included), generate the manifest and rehearse per-architecture assembly and verification locally. Put publish auth in a separate job/trigger from PR and candidate tests. Document SCRIPT-01–07 applicability to assembly and verification. Sign the index and attest the bundle in the protected publish job.
- **Acceptance criteria:**
  - [ ] A disposable bundle-only release records the expected exact commit and bundle hash, and a wrong digest fails. Once the migration handoff exists, a disposable release also resolves to one index spanning both verified native architectures, and a missing architecture fails.
  - [ ] A candidate cannot use the publishing permissions. The cut checklist distinguishes private rehearsal from actual anonymous pulls.
  - [ ] An index or bundle without the expected signature or attestation fails verification when the lock names a signer. The publish job cannot start without the protected environment's approval.
- **Verification:** `bun run verify`, `bun run plans:check`, and the disposable registry publication fixture.
- **Progress:** [ ] Not started

### T2 — Install and roll back the reviewed workflow in an ordinary clone

- **Depends on:** T1
- **Risk:** needs care — workspace integrity and client claims
- **Likely files:** `scripts/dev/`, `templates/devcontainer/`, `tests/`, `docs/consumer-adoption.md`, `specification/README.md`
- **Must not touch:** `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `specification/requests/`
- **Implementation:** Install the selected bundle into its ignored managed location and exercise standalone starter adoption. Verify exact profile names, supported author/reviewer roles and hook compatibility. Use the same pin inputs in CI and post-create where required.
- **Acceptance criteria:**
  - [ ] A supported author and an independent reviewer each discover and use the expected skills from an empty-home clone. Public verification works without agent credentials.
  - [ ] A session in an adopter clone loads only the clone-local skills, with no skill resolved from a home-folder link.
  - [ ] A fork-supplied `.mcp.json`, hook or agent setting in the workspace is not loaded by the shipped reviewer profile, shown by a fixture with a hostile configuration.
  - [ ] Checksum mismatch and unsafe archive layout fail before installation. Repeat setup and joint-pin rollback retain unrelated user files and workspace commits.
  - [ ] A lock with no image pin installs and rolls back normally, and adding the image pin later changes no installed skill.
- **Verification:** `bun run verify`, `bun run skills:test`, `./bootstrap.sh --dry-run`, and standalone author and reviewer fixtures.
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, relevant registered commands pass, and evidence is recorded against the exact revision.
- [ ] Specification changes match delivered behaviour. No unintended paths changed.
- [ ] Reuse existing fixtures and add focused cases for the failure modes specified in the tasks. Browser accessibility is owned by the app.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** Hold the image release until the migration supplies the verified contributor handoff. The bundle release needs only the maintainer's approval of the real root and release. Desktop, unattended and retirement work gate neither.
- **Non-blocking:** [Dev Container migration](archive/dev-container-migration.md) still names `ghcr.io/samata-ml/agent-workflow-devcontainer` and defers to this plan for the V1 name. A maintainer wording amendment can align it.
- **Non-blocking:** Verify keyless signing and artifact attestation for a public repository on the Team plan against GitHub's documentation before T1, and record the result.

## Escalations

None.

## Review fixes

None.
