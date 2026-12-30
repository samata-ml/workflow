# Dev Container release handoff

This handoff gives [V1 workflow bundle publication](../specification/plans/archive/v1-workflow-bundle-publication.md) the reviewed Dev Container inputs, the evidence behind them and the checks still open. It publishes nothing. The [first live release](workflow-release.md#fixtures-and-the-first-live-release), `workflow-bundle-f66b9da334ac`, has since published the image and the bundle. Adopters take the image digest from its `release-manifest.json`, and no placeholder is committed as a digest. The release proves no container readiness, contributor readiness or activation, and the evidence below does not certify any sibling repository.

## Recorded hosted run

One run of `.github/workflows/devcontainer.yml` at one head of the plan branch. All three jobs passed.

- **Head commit:** `00333a30c0ae1de0903db507796aee379a3f086a`
- **Run:** <https://github.com/samata-ml/workflow/actions/runs/51663022753>

| Job                     | Job URL                                                                           | Runner, daemon and image architecture | Docker server | Result |
| ----------------------- | --------------------------------------------------------------------------------- | ------------------------------------- | ------------- | ------ |
| `devcontainer-amd64`    | <https://github.com/samata-ml/workflow/actions/runs/51663022753/job/159696646009> | `x86_64`                              | 28.0.4        | PASS   |
| `devcontainer-arm64`    | <https://github.com/samata-ml/workflow/actions/runs/51663022753/job/159696646291> | `aarch64`                             | 28.0.4        | PASS   |
| `devcontainer-adoption` | <https://github.com/samata-ml/workflow/actions/runs/51663022753/job/159699566437> | `x86_64`                              | 28.0.4        | PASS   |

Fixture index digest: `sha256:28eed50260a44f79a18978e344394d5d22b51ffa4381cc38e630a9c65bdc63cc`. It names a two-platform index in a disposable registry that existed only during the adoption job. It is not a release digest and must never be written to an adopter's configuration.

The required pull request checks `verify`, `static-checks-pins`, `static-checks-zizmor`, `static-checks-unicode` and `static-checks-dco` also succeeded at that head.

### Locked tool versions

From [toolchain.lock.json](../devcontainer/base/toolchain.lock.json) at that head, the same on both platforms:

| Tool   | Version            | Source          |
| ------ | ------------------ | --------------- |
| Bun    | 1.4.3              | release archive |
| Node   | 22.12.0            | release archive |
| dprint | 0.66.3             | release archive |
| Ruff   | 0.17.6             | release archive |
| Git    | 1:2.47.3-0+deb13u1 | Debian snapshot |
| Python | 3.13.5-1           | Debian snapshot |

The lock also pins the Debian base image by digest, the snapshot `20261221T000000Z`, every installed package version and a SHA-256 for each release archive. The container's Python is 3.13.5, while `.github/workflows/verify.yml` uses 3.13.1.

## What was tested

- **Contributor setup:** both native architectures built the base from the lock, refused an altered checksum, opened a clean clone with the pinned Dev Containers CLI and ran `bun run verify` inside it. One editor smoke ran on an arm64 Mac; the [guide](dev-containers.md#what-has-been-exercised) records its versions and limits. It supports no architecture claim.
- **Adopters:** synthetic only. A rendered spoke, a thin child image, a pin change and revert, and the governance starter with the registry stopped. No sibling's code or verification ran.
- **Optional profiles:** desktop SSH and unattended runs are not part of this release evidence and neither gates the image release.

## Final hosted run with all five jobs

One later run at one head of the plan branch, which contains the [legacy retirement procedure](devcontainer-retirement.md). All five `devcontainer-*` jobs passed.

- **Head commit:** `19edaecb697d797cb76c4a3ab8eab70dc93bdf42`
- **Run:** <https://github.com/samata-ml/workflow/actions/runs/52012260731>

| Job                       | Job URL                                                                           | Runner, daemon and image architecture | Docker server | Result |
| ------------------------- | --------------------------------------------------------------------------------- | ------------------------------------- | ------------- | ------ |
| `devcontainer-amd64`      | <https://github.com/samata-ml/workflow/actions/runs/52012260731/job/160817143763> | `x86_64`                              | 28.0.4        | PASS   |
| `devcontainer-arm64`      | <https://github.com/samata-ml/workflow/actions/runs/52012260731/job/160817143586> | `aarch64`                             | 28.0.4        | PASS   |
| `devcontainer-adoption`   | <https://github.com/samata-ml/workflow/actions/runs/52012260731/job/160819664680> | `x86_64`                              | 28.0.4        | PASS   |
| `devcontainer-desktop`    | <https://github.com/samata-ml/workflow/actions/runs/52012260731/job/160817143846> | `x86_64`                              | 28.0.4        | PASS   |
| `devcontainer-unattended` | <https://github.com/samata-ml/workflow/actions/runs/52012260731/job/160817143829> | `x86_64`                              | 28.0.4        | PASS   |

The adoption job's fixture index digest was `sha256:a73bb594f6906e8a592d6c209c7a37e1597b916b849b4f96e537eb4dbc419fc1`, again a disposable fixture value and not a release digest. The required pull request checks also succeeded at that head. The desktop and unattended results cover those optional profiles on hosted `linux/amd64` only.

## Legacy transition rehearsal

The [rehearsal](devcontainer-retirement.md#rehearsal) ran on an arm64 Mac with Docker Desktop at the same head as the run above. It makes no architecture claim, used only disposable clones, synthetic plans and a synthetic ledger, and printed this block:

```text
workflow-legacy-rehearsal v1
head=19edaecb697d797cb76c4a3ab8eab70dc93bdf42
host=Darwin 27.3 arm64
docker_server_version=29.10.2
check.prepare_private=PASS
check.hold_broken_link=PASS
check.hold_missing_disposition=PASS
check.private_verify=PASS
check.contributor_up=PASS
check.contributor_verify=PASS
check.cutover_applied=PASS
check.cutover_reverted=PASS
check.contributor_verify_after_revert=PASS
check.private_verify_after_revert=PASS
check.contributor_commit_kept=PASS
check.source_and_evidence_unchanged=PASS
result=PASS
```

## Reuse in V1 publication

Reuse these reviewed paths. Do not reimplement them in the publishing lane.

| Path                                                                        | What it provides                                |
| --------------------------------------------------------------------------- | ----------------------------------------------- |
| [devcontainer/base/](../devcontainer/base/)                                 | Base recipe, inputs, lock and installer         |
| [.devcontainer/devcontainer.json](../.devcontainer/devcontainer.json)       | Hub contributor configuration                   |
| [scripts/dev/post-create](../scripts/dev/post-create)                       | Contributor setup                               |
| [templates/devcontainer/](../templates/devcontainer/)                       | Spoke and governance starters and their checker |
| [.github/workflows/devcontainer.yml](../.github/workflows/devcontainer.yml) | Read-only fork CI, with no publishing rights    |

Publishing needs its own workflow and trigger. Pull request jobs and candidate tests never receive a publishing credential.

## Legacy retirement

[V1 workflow bundle publication](../specification/plans/archive/v1-workflow-bundle-publication.md) and [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md) receive the inspected [replacement inventory](devcontainer-retirement.md#inventory) and the runnable [rehearsal](devcontainer-retirement.md#rehearsal). The rehearsal uses synthetic plans and a synthetic ledger. Each owner keeps its real ledger private and records its own fresh-clone and rollback evidence before retiring an active instruction.

## Gates before release

The hosted run above is evidence about a plan branch. It does not replace either gate.

1. **Publish gate.** The publish job runs from a protected default-branch revision in a protected environment that needs the maintainer's approval and holds the only publish credential. The maintainer approves every public release. The release manifest records the public source commit, the image index digest, the bundle SHA-256, the signer identity and the attestation reference.
2. **Anonymous fork gate.** Before enabling the V1 lane, the maintainer repeats the build and verification on an actual public fork, confirms that the fork's workflow permissions are read-only, and pulls the released image and bundle anonymously by their exact pins. A private rehearsal does not count.

The publish gate passed with the [first live release](workflow-release.md#fixtures-and-the-first-live-release). The anonymous fork gate remains pending.

## Cut order

The [cut record](v1-cut-record.md) holds the order, owners and evidence of the V1 cuts.

1. **Governance starts first and on its own.** It builds locally from its own copy of the recipe, with no hub image, bundle or pin, supplies its own policy checks and publishes its first revision before the hub pins it.
2. **Phase 1.** Publish the workflow bundle, which does not wait for the image. The first live release included the image index, its signature and its digest. The `web-ml` cut follows as [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md) orders it.
3. **Phase 2.** Governance pin adoption, conformance activation, the app cut, datasets adoption and retirement of the legacy hub, in the order that plan records. Each repository verifies and lands its own adoption.

## Rollback and stop conditions

Hold the release or the adoption when any of these occurs:

- a pinned digest, archive or package is missing, or a tag or URL now serves different bytes;
- an anonymous pull of the image or bundle fails, or needs a credential;
- the bundle checksum, image signature or attestation is missing or does not match the lock;
- either architecture is missing from the index, or its hosted job did not pass natively;
- a publisher's checksum differs from the lock;
- a fork or candidate job can reach a publishing permission.

To roll back, revert the adopter's image, bundle and source pins together in one commit and rebuild with `--remove-existing-container`. Never move a published digest or repoint a release at different bytes. Publish a new release instead.

## Third-party inputs for release review

The licences below are the publishers' own designations as generally known. They have not been audited against the built image, so release review must confirm them, including the notices for bundled components.

| Input                                           | Origin                                                                           | Licence to confirm                             |
| ----------------------------------------------- | -------------------------------------------------------------------------------- | ---------------------------------------------- |
| Debian `trixie-slim` base and snapshot packages | `docker.io/library/debian`, `snapshot.debian.org`                                | Per package, in `/usr/share/doc/*/copyright`   |
| Bun                                             | <https://github.com/oven-sh/bun/releases>                                        | MIT, with bundled components under other terms |
| Node.js                                         | <https://nodejs.org/dist/>                                                       | MIT, with bundled components under other terms |
| dprint                                          | <https://github.com/dprint/dprint/releases>                                      | MIT                                            |
| Ruff                                            | <https://github.com/astral-sh/ruff/releases>                                     | MIT                                            |
| Prettier 3.10.1 (installed by `npm ci`)         | npm registry, locked by `package-lock.json`                                      | MIT                                            |
| Dev Containers CLI 0.89.0 (host and CI)         | npm registry                                                                     | MIT                                            |
| Distribution registry (CI fixture only)         | `docker.io/library/registry`, pinned by digest                                   | Apache-2.0                                     |
| GitHub Actions used by the workflow             | `actions/checkout`, `setup-node`, `upload-artifact`, `download-artifact`, by SHA | MIT                                            |

## Not yet decided

Making any `devcontainer-*` job required or optional merge evidence is a separate change for the maintainer to review. It changes `.github/pr-evidence.json`, its mirror in `templates/github/` and the repository ruleset together. Today no `devcontainer-*` job is merge evidence.
