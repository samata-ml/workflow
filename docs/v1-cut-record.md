# V1 cut record

This is the one record of the evidence for the V1 cuts. The [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md) plan records the cuts here. The owners supply the evidence.

Each evidence row is `matched`, `mismatched`, `unverified` or `outstanding`, and names its owner and a public link or object ID. An outstanding or held row never completes a task or satisfies a dependency. The same applies to a `mismatched` or `unverified` row, and to a setting that reads `FAIL` or `NOT RUN`.

This record holds public facts only: repository paths, public URLs, object IDs, digests, dates and maintainer decisions. It grants no authorisation (see [Reserved for humans](#reserved-for-humans)). A published bundle or image alone proves no container readiness, contributor readiness, activation or release authority.

## Cut table

| Order                                      | Owner and dependency                                                                                                                                                                                                                                                                                                   | Acceptance evidence                                                                                                                                                                                                                                                                                                                                                                             | State       |
| ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------- |
| Parallel now                               | [Governance bootstrap](../specification/plans/governance-repository-bootstrap.md), [repository hardening](../specification/plans/public-repository-hardening.md), [conformance gate](../specification/plans/v1-conformance-gate.md) T1 design, app and library documents and tests, datasets provenance                | Reviewed boundaries, corrected active text, explicit exceptions and returned owner evidence. Rehearsals use synthetic fixtures. No activation is claimed.                                                                                                                                                                                                                                       | outstanding |
| 1.1 Workflow distribution                  | [Archived bundle publication](../specification/plans/archive/v1-workflow-bundle-publication.md), the [release record](workflow-release.md), [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md). Precondition: `v1-cut-prerequisites` merged to `main`, then the V1 sibling cuts branch refreshed from `main` | The first live release and its approval, cited. Anonymous download, manifest, source, bundle checksum and attestation, signed image index with `linux/amd64` and `linux/arm64`: recorded as passed. Second release with its own approval, real read-only public fork, and rollback between the two releases: outstanding until V1 sibling cuts records them.                                    | outstanding |
| 1.2 Library root and first npm publication | Library owner, maintainer, [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md)                                                                                                                                                                                                                                | Requalified parentless projection with the library documents applied, credential and path scan, lawful fixtures, native and installed-browser evidence, approved issue migration, protected final tag, release and exact archive qualification. Only this first separately authorised publication uses the two deferrals.                                                                       | outstanding |
| Outside contributions (each target)        | Target owner, Part C and the contribution restriction below, separate from visibility                                                                                                                                                                                                                                  | Fresh public fork, documented native route, automatic locked container install, no account or sibling checkout, focused and full verification, working commit hook and rebuild. Library: pinned Zig and Emscripten build and an example. App: application and Storybook in a browser, Firefox and WebKit. Positive and negative protected evidence before any claim of independent enforcement. | outstanding |
| 2.1 Binding policy adoption                | [Governance bootstrap](../specification/plans/governance-repository-bootstrap.md) T1 and T2, governance owner                                                                                                                                                                                                          | The ratified, signed governance `1.0.0` release: reproducible summary, signed source, rule and `REVIEW.md` mapping, no unresolved tested obligation. Offline and online checks catch missing, mismatched, redirected or locally forged pins. Merged adoption PRs in workflow (an ordinary PR outside V1 sibling cuts) and `web-ml`, then at each later cut.                                     | outstanding |
| 2.2 Independent conformance                | [Conformance gate](../specification/plans/v1-conformance-gate.md) T1 and T2, repository hardening, human maintainers                                                                                                                                                                                                   | Protected public suite, compatible policy and suite pair, independent App result, live fork and exact-digest publication rehearsals, active ruleset readback and rollback. Gates later library releases and the app cut. `bun run conformance:local` registered in `web-ml`.                                                                                                                    | outstanding |
| 2.3 Public app and V1                      | App owner's public release plan, approved public library, verified dataset input, independent profiles                                                                                                                                                                                                                 | Equivalent clean root, old saved projects readable, production checks on the exact deployable assets, privacy and accessibility disposition, one protected publisher, host checks and recovery. No reliance on an untested rebuild. `bun run conformance:local` registered in `app`.                                                                                                            | outstanding |
| 2.4 Datasets workflow and retirement       | Datasets owner, [V1 sibling cuts](../specification/plans/v1-sibling-cuts.md), [retirement procedure](devcontainer-retirement.md)                                                                                                                                                                                       | Datasets workflow and policy adoption with current provenance intact, remaining issue and citation dispositions, proved rollback and no private runtime dependency. Earlier dataset validation imposes no retrospective gate on the existing tag.                                                                                                                                               | outstanding |

**Contribution restriction.** Until independent protection is demonstrated, a target may merge only reviewed low-risk editorial changes from outside contributors, and only after it passes Part C and its contributor rehearsal (maintainer decision of 2026-12-29).

## Phase 1.1 evidence

| Evidence                                                                                     | State       | Owner      | Link or object ID                                                                                                                                                                                                                                                                                                                                                                                    |
| -------------------------------------------------------------------------------------------- | ----------- | ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| First live release citation                                                                  | matched     | maintainer | [`workflow-bundle-f66b9da334ac`](https://github.com/samata-ml/workflow/releases/tag/workflow-bundle-f66b9da334ac), published 2026-12-29 through the approval-gated publish job; commit `f66b9da334accb91132c4b8474ef6e777b2daef9`; image index `sha256:5fea02f777094a77e66e7d49b084771d32ba58f287c911780c8c1b29ae776101` ([release record](workflow-release.md#fixtures-and-the-first-live-release)) |
| Consumer lock reconciliation with the release's source commit, manifest, bundle and image    | outstanding | maintainer | —                                                                                                                                                                                                                                                                                                                                                                                                    |
| Repeat on a real public fork with read-only CI                                               | outstanding | maintainer | —                                                                                                                                                                                                                                                                                                                                                                                                    |
| Second workflow release, from a `main` commit that contains the `v1-cut-prerequisites` merge | outstanding | maintainer | —                                                                                                                                                                                                                                                                                                                                                                                                    |
| Recorded approval of the second release                                                      | outstanding | maintainer | —                                                                                                                                                                                                                                                                                                                                                                                                    |
| Pin rollback rehearsal between the two releases                                              | outstanding | maintainer | —                                                                                                                                                                                                                                                                                                                                                                                                    |
| Part C readback on `samata-ml/workflow`                                                      | outstanding | maintainer | —                                                                                                                                                                                                                                                                                                                                                                                                    |

## Library publication

| Evidence                                                                            | State       | Owner         | Link or object ID |
| ----------------------------------------------------------------------------------- | ----------- | ------------- | ----------------- |
| Authorised source commit                                                            | outstanding | library owner | —                 |
| Final tag                                                                           | outstanding | library owner | —                 |
| Archive digest                                                                      | outstanding | library owner | —                 |
| Approval date and approver role                                                     | outstanding | maintainer    | —                 |
| Owner of the publication                                                            | outstanding | library owner | —                 |
| Package name outcome                                                                | outstanding | library owner | —                 |
| Publication readback                                                                | outstanding | library owner | —                 |
| Only if npm refuses the unscoped name: the refused attempt                          | outstanding | library owner | —                 |
| Only if npm refuses the unscoped name: the renamed archive's new final tag          | outstanding | library owner | —                 |
| Only if npm refuses the unscoped name: the renamed archive's digest                 | outstanding | library owner | —                 |
| Only if npm refuses the unscoped name: its separate approval date and approver role | outstanding | maintainer    | —                 |

### Publication qualification

| Evidence                                                 | State       | Owner         | Link or object ID |
| -------------------------------------------------------- | ----------- | ------------- | ----------------- |
| Approved final tag and source                            | outstanding | library owner | —                 |
| Installed browser and worker results                     | outstanding | library owner | —                 |
| Canonical compressed archive digest                      | outstanding | library owner | —                 |
| Manifest                                                 | outstanding | library owner | —                 |
| Provenance                                               | outstanding | library owner | —                 |
| Matching GitHub and npm download bytes after publication | outstanding | library owner | —                 |

## Recorded deferrals

| Deferral         | Status | Owners                                    | Opened | Closure evidence                                                                                                                                                                                    | Closed |
| ---------------- | ------ | ----------------------------------------- | ------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| Governance pin   | open   | governance owner                          |        | Signed ratification release, full source commit, approved summary digest, reviewed adopter changes, offline and online parity and negative fixtures                                                 |        |
| Independent gate | open   | human maintainers of the conformance gate |        | Approved policy and suite pair, protected settings readback, positive and negative fork runs on the exact source, recovery and digest-bound publication rehearsal, named activation record and date |        |

The opened date stays empty until the first library publication. A further publication before both deferrals close, including a security fix, needs a new recorded decision.

## Per-cut settings

The three parts are those of the [settings baseline](repository-settings-baseline.md). A result is `PASS`, `FAIL` or `NOT RUN`, and `NOT RUN` counts as outstanding. `NOT RUN` means that this record holds no readback yet.

| Repository              | Item                            | Result  | Readback date | Owner      | Link or object ID |
| ----------------------- | ------------------------------- | ------- | ------------- | ---------- | ----------------- |
| `samata-ml/workflow`    | Part A                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/workflow`    | Part B                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/workflow`    | Part C                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/workflow`    | Private vulnerability reporting | NOT RUN | —             | maintainer | —                 |
| `samata-ml/governance`  | Part A                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/governance`  | Part B                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/governance`  | Part C                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/governance`  | Private vulnerability reporting | NOT RUN | —             | maintainer | —                 |
| `samata-ml/web-ml`      | Part A                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/web-ml`      | Part B                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/web-ml`      | Part C                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/web-ml`      | Private vulnerability reporting | NOT RUN | —             | maintainer | —                 |
| `samata-ml/app`         | Part A                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/app`         | Part B                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/app`         | Part C                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/app`         | Private vulnerability reporting | NOT RUN | —             | maintainer | —                 |
| `samata-ml/datasets`    | Part A                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/datasets`    | Part B                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/datasets`    | Part C                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/datasets`    | Private vulnerability reporting | NOT RUN | —             | maintainer | —                 |
| `samata-ml/conformance` | Part A                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/conformance` | Part B                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/conformance` | Part C                          | NOT RUN | —             | maintainer | —                 |
| `samata-ml/conformance` | Private vulnerability reporting | NOT RUN | —             | maintainer | —                 |

## Contributor readiness

### `web-ml`

| Item                                                                                  | State       | Owner         | Revision | Pins | Commands | Result | Architecture | Link or object ID |
| ------------------------------------------------------------------------------------- | ----------- | ------------- | -------- | ---- | -------- | ------ | ------------ | ----------------- |
| Part C and the contribution restriction                                               | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Fresh public fork                                                                     | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Documented native route                                                               | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Automatic locked container install                                                    | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| No account or sibling checkout                                                        | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Focused verification                                                                  | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Full verification                                                                     | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Working commit hook                                                                   | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Rebuild                                                                               | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Pinned Zig and Emscripten build                                                       | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| An example                                                                            | outstanding | library owner | —        | —    | —        | —      | —            | —                 |
| Positive and negative protected evidence, before any claim of independent enforcement | outstanding | library owner | —        | —    | —        | —      | —            | —                 |

### `app`

| Item                                                                                  | State       | Owner     | Revision | Pins | Commands | Result | Architecture | Link or object ID |
| ------------------------------------------------------------------------------------- | ----------- | --------- | -------- | ---- | -------- | ------ | ------------ | ----------------- |
| Part C and the contribution restriction                                               | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Fresh public fork                                                                     | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Documented native route                                                               | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Automatic locked container install                                                    | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| No account or sibling checkout                                                        | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Focused verification                                                                  | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Full verification                                                                     | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Working commit hook                                                                   | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Rebuild                                                                               | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Application in a browser                                                              | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Storybook in a browser                                                                | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Firefox                                                                               | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| WebKit                                                                                | outstanding | app owner | —        | —    | —        | —      | —            | —                 |
| Positive and negative protected evidence, before any claim of independent enforcement | outstanding | app owner | —        | —    | —        | —      | —            | —                 |

## Document obligations

| Owner                                                   | Obligation                                                                             | State       | Link or object ID |
| ------------------------------------------------------- | -------------------------------------------------------------------------------------- | ----------- | ----------------- |
| `web-ml` (library owner)                                | The projection commit that holds its revised documents, and the requalification record | outstanding | —                 |
| `app` (app owner)                                       | The root commit that holds its revised documents                                       | outstanding | —                 |
| Governance (governance owner)                           | Its ratified documents and boundary register                                           | outstanding | —                 |
| Workflow (maintainer)                                   | No `VISION.md` or `ARCHITECTURE.md` is required for V1                                 | outstanding | —                 |
| Datasets (datasets owner)                               | No `VISION.md` or `ARCHITECTURE.md` is required for V1                                 | outstanding | —                 |
| Conformance (human maintainers of the conformance gate) | No `VISION.md` or `ARCHITECTURE.md` is required for V1                                 | outstanding | —                 |

## Datasets evidence

The datasets and app owners supply these.

| Evidence         | Items                                                                                        | State       | Owner          | Link or object ID |
| ---------------- | -------------------------------------------------------------------------------------------- | ----------- | -------------- | ----------------- |
| Source           | Revision, default branch, tag object, peeled commit and tree                                 | outstanding | datasets owner | —                 |
| Consumer         | Literal app dependency, lock entry, resolved object, integrity and installed metadata        | outstanding | app owner      | —                 |
| Prepared content | Sample IDs, ordered columns, types, default target, source and prepared digests, retired IDs | outstanding | datasets owner | —                 |
| Rights           | Package, metadata, source and redistribution permissions, recorded separately                | outstanding | datasets owner | —                 |
| Classroom use    | Codebook, transformation, label type and group definitions                                   | outstanding | datasets owner | —                 |

## Reserved for humans

Each of these needs separate human authorisation:

- publication;
- governance ratification;
- conformance activation;
- a settings change;
- a root or tag push;
- a visibility change;
- credential distribution;
- a merge;
- a release.

Nothing in this record grants any of them. An agent applies no setting, pushes nothing and publishes nothing.
