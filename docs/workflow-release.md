# Workflow bundle release

`.github/workflows/publish-workflow.yml` publishes the workflow bundle from one reviewed `main`
commit as a GitHub release tagged `workflow-bundle-<first 12 hex of commit>`, and the Dev Container
base image of the same commit to `ghcr.io/samata-ml/workflow-devcontainer`. Only the maintainer
dispatches it and approves it.

## Release assets

| Asset                                  | Content                                                                                                        |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `workflow-bundle.tar.gz`               | Every `global-skills/<name>/` with a `SKILL.md`, the scout subagent, the installer and `bundle-manifest.json`. |
| `workflow-bundle.tar.gz.sigstore.json` | The GitHub artifact attestation of the tarball, a Sigstore bundle.                                             |
| `release-manifest.json`                | The repository, commit, tarball SHA-256, asset names, signer identity and issuer, and the image pin.           |

`templates/public-release/build_bundle.py` builds the tarball and `release-manifest.json`. Two
builds of one commit on the same platform and toolchain are byte-identical; its tests prove only
that. The gzip bytes depend on the zlib that compresses them, so compare builds from different
platforms by the uncompressed tar (release checklist step 6). It runs `scan_root.py` over the bundle set and refuses to
build on any finding.

## Links in the bundle

Installed skills link to documents that the bundle does not hold. Before the scan,
`build_bundle.py` rewrites each such link in a bundled `.md` file to
`https://github.com/samata-ml/workflow/blob/<full commit>/<repository path>`, keeping any
`#fragment`. Every rewritten link names the reviewed commit the bundle was built from, so an
adopter reads the text that was reviewed with its skills. Following one needs access to
`github.com`. These files therefore differ from their blobs at the commit, and
`bundle-manifest.json` records the digests of the rewritten bytes.

Only an inline or reference-definition link whose target is a file in that commit and lies outside
the bundle is rewritten. Links inside the bundle, absolute URLs and text in code blocks or code
spans stay unchanged. A link to a path the commit lacks, to a directory, with a `?` query or out of
the repository also stays unchanged, and the strict scan still fails the build on it. So does a
link into an `archive` directory. The source checkout is never written.

## Image

The jobs `build-image-amd64` and `build-image-arm64` build `devcontainer/base/`, with its locked
toolchain, on native `ubuntu-24.04` and `ubuntu-24.04-arm` runners. They can only read the
repository. Each uploads one OCI-layout archive, built with `--provenance=false --sbom=false` so
that it holds exactly one image manifest. The integrity evidence of the image is the cosign
signature on the index digest.

The `publish` job, after approval, then:

1. refuses a commit that already has a release, so that no release tag moves;
2. checks that each archive lists exactly one image manifest, of the expected platform
   (`build_bundle.py check-image`);
3. pushes each with `skopeo copy` under the tag `<first 12 hex of commit>-<arch>`;
4. creates one OCI index tagged `<first 12 hex of commit>` from the two pushed digests;
5. signs the index digest keylessly with the cosign pinned in the example lock;
6. records `image` (`reference`, `digest`) in `release-manifest.json` (`build_bundle.py add-image`).

`skopeo` comes from the runner image, and the job prints its version. The `ubuntu-24.04` image
`20261129.29.1` lists Skopeo 1.13.3
([runner image readme](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md),
read 2026-12-28). A job without `skopeo` fails before it pushes anything.

A job that fails after step 3 leaves untagged or tagged images but no release. Nothing pins them;
dispatch again.

### Image verification

When a lock has `image`, `install_workflow.py verify` also checks, without credentials, that the
registry serves an index with exactly the locked digest, that the index holds `linux/amd64` and
`linux/arm64`, and that `cosign verify` accepts its signature for the lock's signer identity and
issuer. `install` does not check the image; run `verify` after changing the pin.

## One-time environment setup

The maintainer does this once in the repository's GitHub settings, before the first release.

1. Open **Settings > Environments > New environment** and name it `release`.
2. Under **Deployment protection rules**, select **Required reviewers** and add the maintainer.
3. Under **Deployment branches and tags**, choose **Selected branches and tags** and add the branch
   `main` only.
4. Add no environment secrets or variables. The publish job uses only its own `GITHUB_TOKEN` and
   OIDC token.

Without this environment GitHub creates an unprotected one on first use, so set it up first.

## Release checklist

1. The commit to publish is the head of `main`, was reviewed through a pull request and has a green
   `verify` run.
2. Build it locally from the repository root, with output files outside the checkout. Replace
   `<commit>` with the full commit ID; a refusal here is a refusal in the workflow too.

   ```bash
   python3 templates/public-release/build_bundle.py --source <commit> \
       --bundle /tmp/workflow-bundle.tar.gz --release-manifest /tmp/release-manifest.json
   ```

3. In **Actions > publish-workflow**, choose **Run workflow** on `main`.
4. Check that the run's commit is the reviewed one, then approve the `release` environment.
5. After the first image release only, open the organisation's **Packages >
   workflow-devcontainer > Package settings** and change the visibility to **Public**. GitHub
   creates a new package as private, and adopters pull it anonymously.
6. Confirm the anonymous download, attestation and image as below, and check that the tarball
   SHA-256 equals `bundle.sha256` in `release-manifest.json`. Compare your local build by the
   SHA-256 of the uncompressed tar, because a different zlib (a macOS build, for example)
   compresses the same tar to different gzip bytes:

   ```bash
   gzip -dc workflow-bundle.tar.gz | shasum -a 256
   gzip -dc /tmp/workflow-bundle.tar.gz | shasum -a 256
   ```

Never replace the assets of a published release. Publish a new commit instead.

## Confirm from a credential-free shell

Run this in an empty temporary directory, with no `GITHUB_TOKEN`, no `gh` sign-in and a temporary
`HOME`. It needs cosign **v3.1.7**, the version these flags were confirmed against. Replace `<tag>`
with the release tag.

```bash
base=https://github.com/samata-ml/workflow/releases/download/<tag>
curl --fail --location --remote-name "$base/workflow-bundle.tar.gz"
curl --fail --location --remote-name "$base/workflow-bundle.tar.gz.sigstore.json"
curl --fail --location --remote-name "$base/release-manifest.json"
shasum -a 256 workflow-bundle.tar.gz
HOME="$PWD/home" TUF_ROOT="$PWD/sigstore" cosign verify-blob-attestation \
    --bundle workflow-bundle.tar.gz.sigstore.json \
    --certificate-identity https://github.com/samata-ml/workflow/.github/workflows/publish-workflow.yml@refs/heads/main \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    --type slsaprovenance1 \
    workflow-bundle.tar.gz
```

Expect the SHA-256 from the release manifest and `Verified OK` from cosign.

In the same shell, check the image. Replace `<digest>` with `image.digest` from the release
manifest.

```bash
HOME="$PWD/home" TUF_ROOT="$PWD/sigstore" cosign verify \
    --certificate-identity https://github.com/samata-ml/workflow/.github/workflows/publish-workflow.yml@refs/heads/main \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    ghcr.io/samata-ml/workflow-devcontainer@<digest>
```

Expect exit status `0` and the verified claims naming `<digest>`.

### Basis for the cosign command

Confirmed on 2026-12-23 against the cosign v3.1.7 command reference and source:

- `--bundle`, `--certificate-identity`, `--certificate-oidc-issuer` and `--type` are supported.
  `--type` defaults to `custom`, so `slsaprovenance1` must be given.
- `--new-bundle-format` defaults to true and is deprecated, so it is not passed.
- `TUF_ROOT` is the Sigstore TUF cache directory. cosign fetches the trusted root through it, so
  verification needs the Sigstore TUF host even though the attestation bundle is a local file.
- GitHub uses the Sigstore public good instance for artifact attestations of public repositories.

GitHub's own offline guide uses `gh attestation verify`; the first live release (below) confirmed
the cosign command end to end.

## Disposable registry rehearsal

This runs the image steps of the workflow against a local registry. It needs Docker with Buildx
(Docker Desktop on macOS), network access to Docker Hub, `quay.io` and the Debian snapshot, and no
sign-in. It publishes nothing. It cannot rehearse the keyless signature, which needs GitHub's OIDC
token. Run every command from the repository root in one shell.

```bash
work=$(mktemp -d)
registry=127.0.0.1:5001/workflow-devcontainer
docker network create workflow-rehearsal
docker run -d --name workflow-rehearsal-registry --network workflow-rehearsal -p 127.0.0.1:5001:5000 \
    docker.io/library/registry:2@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373
docker buildx create --name workflow-rehearsal --driver docker-container
```

Build both platforms with the workflow's recipe. The platform that is not the host's is emulated
and much slower.

```bash
docker buildx build --builder workflow-rehearsal --platform linux/amd64 --provenance=false --sbom=false \
    --output type=oci,dest="$work/image-amd64.oci.tar" devcontainer/base
docker buildx build --builder workflow-rehearsal --platform linux/arm64 --provenance=false --sbom=false \
    --output type=oci,dest="$work/image-arm64.oci.tar" devcontainer/base
python3 templates/public-release/build_bundle.py check-image --archive "$work/image-amd64.oci.tar" --platform linux/amd64
python3 templates/public-release/build_bundle.py check-image --archive "$work/image-arm64.oci.tar" --platform linux/arm64
```

Both checks print nothing and exit `0`. Push each archive with `skopeo` 1.13.3, the runner's
version, from its container image:

```bash
for arch in amd64 arm64; do
    docker run --rm --network workflow-rehearsal -v "$work:/work" --entrypoint skopeo \
        quay.io/skopeo/stable@sha256:4853591bd1d2a13c6fd1ede57fa234503d08a6f7a0e0f455dcffd5c920fc8fba \
        copy --preserve-digests --dest-tls-verify=false --digestfile "/work/${arch}.digest" \
        "oci-archive:/work/image-${arch}.oci.tar" \
        "docker://workflow-rehearsal-registry:5000/workflow-devcontainer:rehearsal-${arch}"
done
docker buildx imagetools create --tag "${registry}:rehearsal" \
    "${registry}@$(cat "$work/amd64.digest")" "${registry}@$(cat "$work/arm64.digest")"
docker buildx imagetools inspect "${registry}:rehearsal" --format '{{.Manifest.Digest}}'
docker buildx imagetools inspect --raw "${registry}:rehearsal"
```

The first `inspect` prints the index digest, `sha256:` and 64 hex characters. The second prints an
`application/vnd.oci.image.index.v1+json` index with exactly a `linux/amd64` and a `linux/arm64`
manifest, whose digests are those in the two `.digest` files. Record the commands, the commit and
the index digest. It is a fixture value, never a release pin. Then clean up:

```bash
docker rm -f workflow-rehearsal-registry
docker network rm workflow-rehearsal
docker buildx rm workflow-rehearsal
rm -r "$work"
```

## Fixtures and the first live release

The tests in `templates/public-release/` and `templates/github/` use temporary repositories and
read the workflow file. They publish nothing, contact no host and do not exercise GitHub's
environment protection, attestation or release APIs. The first live publication, and its evidence,
belong to the V1 cut (`specification/plans/v1-sibling-cuts.md`, phase 1). The image fixtures
likewise use a fake registry and verifier.

The first live release, `workflow-bundle-f66b9da334ac` (commit
`f66b9da334accb91132c4b8474ef6e777b2daef9`, published 2026-12-29), passed every check from a
credential-free shell with cosign v3.1.7: the tarball SHA-256 matched `release-manifest.json`,
`cosign verify-blob-attestation` printed `Verified OK`, the anonymously pulled index
`sha256:5fea02f777094a77e66e7d49b084771d32ba58f287c911780c8c1b29ae776101` held exactly
`linux/amd64` and `linux/arm64`, and `cosign verify` accepted the image's keyless signature.

This release does not complete phase 1.1. The [cut record](v1-cut-record.md#phase-11-evidence) lists
the checks still outstanding: the consumer lock reconciliation, the public fork repeat, the second
release and its approval, the pin rollback rehearsal and the Part C readback.
