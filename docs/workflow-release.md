# Workflow bundle release

`.github/workflows/publish-workflow.yml` publishes the workflow bundle from one reviewed `main`
commit as a GitHub release tagged `workflow-bundle-<first 12 hex of commit>`. Only the maintainer
dispatches it and approves it.

## Release assets

| Asset                                  | Content                                                                                                        |
| -------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `workflow-bundle.tar.gz`               | Every `global-skills/<name>/` with a `SKILL.md`, the scout subagent, the installer and `bundle-manifest.json`. |
| `workflow-bundle.tar.gz.sigstore.json` | The GitHub artifact attestation of the tarball, a Sigstore bundle.                                             |
| `release-manifest.json`                | The repository, commit, tarball SHA-256, asset names and the signer identity and issuer.                       |

`templates/public-release/build_bundle.py` builds the tarball and `release-manifest.json`. Two
builds of one commit are byte-identical. It runs `scan_root.py` over the bundle set and refuses to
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
5. Confirm the anonymous download and attestation as below, and check that the tarball SHA-256
   equals `bundle.sha256` in `release-manifest.json` and in your local build.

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

### Basis for the cosign command

Confirmed on 2026-12-23 against the cosign v3.1.7 command reference and source:

- `--bundle`, `--certificate-identity`, `--certificate-oidc-issuer` and `--type` are supported.
  `--type` defaults to `custom`, so `slsaprovenance1` must be given.
- `--new-bundle-format` defaults to true and is deprecated, so it is not passed.
- `TUF_ROOT` is the Sigstore TUF cache directory. cosign fetches the trusted root through it, so
  verification needs the Sigstore TUF host even though the attestation bundle is a local file.
- GitHub uses the Sigstore public good instance for artifact attestations of public repositories.

No cosign run against a real GitHub attestation has happened yet. GitHub's own offline guide uses
`gh attestation verify`. The first live release is therefore the first end-to-end proof; if cosign
rejects the attestation then, do not adopt the release, and reopen the plan.

## Fixtures and the first live release

The tests in `templates/public-release/` and `templates/github/` use temporary repositories and
read the workflow file. They publish nothing, contact no host and do not exercise GitHub's
environment protection, attestation or release APIs. The first live publication, and its evidence,
belong to the V1 cut (`specification/plans/v1-sibling-cuts.md`, phase 1).
