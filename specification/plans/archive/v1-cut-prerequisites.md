# Hub prerequisites for the V1 sibling cuts

**Status:** archived | **Updated:** 2026-12-30T10:46:38Z
**Authors:** Claude Code (claude-opus-5-6), Claude Code (claude-opus-5-5) | **Created:** 2026-12-29T23:51:28Z
**Verified by:** Claude Code (claude-opus-5-6) | **Verified:** 2026-12-30T00:45:42Z | **Verification:** approved
**Verified hash:** sha256:0b8c928469b08f1e94abccec9c573551a90e65c7a0eb7350a75dd04ffe1948b5
**Implementation verified by:** Claude Code (claude-opus-5-6) | **Implementation verified:** 2026-12-30T10:46:38Z

**History:** [history/v1-cut-prerequisites.md](history/v1-cut-prerequisites.md)

## Goal

**Current behaviour:** The starter checker refuses preview port settings. The spoke starter's setup hook installs npm dependencies only and never installs the workflow pin. No single record holds the evidence of the V1 cuts, and two documents still say that nothing is published, although the first live release, `workflow-bundle-f66b9da334ac`, passed its anonymous verification on 2026-12-29 ([release record](../../../docs/workflow-release.md#fixtures-and-the-first-live-release)).

**Target behaviour:** The hub changes that every sibling cut needs are on `main` before the first cut: the checker accepts reviewed preview settings, a fresh container installs locked dependencies and, on `main`, the pinned workflow, and `docs/v1-cut-record.md` exists with its outstanding evidence visible.

**Why:** A plan reaches `main` in one pull request after closure. [V1 sibling cuts](../v1-sibling-cuts.md) closes only after the last cut, so these changes need their own plan (maintainer decision of 2026-12-29). That plan records the cuts. On `main` it is still the stub, and its revision lands when it closes.

## Scope

**In scope**

- Preview port settings in the starter checker (T1).
- Locked dependencies and the workflow pin in the spoke starter's setup hook, under the installer trust rule (T2).
- The cut record in its starting state, the maintainer queue item and corrected release statements (T3).

**Out of scope**

- Producing or recording evidence for any cut, the public fork repeat, the second workflow release, the pin rollback rehearsal and the Part C readback. [V1 sibling cuts](../v1-sibling-cuts.md) records them.
- Changes to the workflow installer, the governance starter, this repository's own Dev Container and any sibling repository.
- `hostRequirements`, which stays refused.

**Constraints and invariants**

- An outstanding or held item never completes a task or satisfies a dependency, in this plan or in a plan that reads the cut record. The record starts with every row outstanding except the phase 1.1 release citation. That is its expected starting state, not a hold that completes anything.
- Separate human authorisation is needed for every publication, governance ratification, conformance activation, settings change, root or tag push, visibility change, credential distribution, merge and release. No task in this plan, and no record it produces, grants any of them. An agent applies no setting, pushes nothing and publishes nothing.
- A published bundle or image alone proves neither container readiness, contributor readiness, activation nor release authority.
- Records in this public repository hold public facts only: repository paths, public URLs, object IDs, digests, dates and maintainer decisions. No private paths, private review identifiers or credentials.
- Setup writes no tracked file, index entry or ref.

## Required reading

- [Consumer adoption](../../../docs/consumer-adoption.md#clone-local-workflow-install), "Set up": step 4 is the installer trust rule.
- [Dev Containers](../../../docs/dev-containers.md#adopting-in-another-repository), "Adopting in another repository" and "Release handoff".
- [Release record](../../../docs/workflow-release.md#fixtures-and-the-first-live-release): the release that the cut record cites.
- [Release handoff](../../../docs/devcontainer-release-handoff.md), introduction, "Gates before release" and "Cut order".
- [Settings baseline](../../../docs/repository-settings-baseline.md), Parts A to C: the per-cut settings rows.

## Codebase context

Facts from `main` at `2d066a6`.

- **Relevant specifications:** `specification/HUMAN.md` is the maintainer queue. `docs/devcontainer-release-handoff.md` "Gates before release" says that both gates are pending, though the publish gate has passed.
- **Relevant implementation:**
  - `templates/devcontainer/check_starter.py` lists the accepted settings in `ALLOWED_KEYS` (line 29) and refuses every other key in `check` (line 110), so `forwardPorts`, `portsAttributes` and `hostRequirements` are refused.
  - `templates/devcontainer/spoke/scripts/dev/container-setup` runs `timeout 600 npm ci` when `package-lock.json` exists, then sets `core.hooksPath` when it is unset and `.githooks` exists. It refuses a linked worktree. The governance starter has an identical copy.
  - `templates/public-release/install_workflow.py` is copied by adopters to `scripts/dev/install-workflow.py`. `install` reads `scripts/dev/workflow.lock.json` and resolves `DEFAULT_TRUSTED_REF`, `refs/heads/main`, but does not check which branch is checked out. It exits `0`, `1` on refusal and `2` on usage errors, including a missing trusted ref.
- **Tests and commands:** `global-skills/verify-plan/scripts/test_devcontainer_contract.py` holds `PostCreateTest`, whose fake `npm`, `bun` and `timeout` log their arguments and whose `python3` is the real interpreter, and `StarterTest`. No test covers ports or runs the spoke hook beyond its usage, and no test compares the spoke and governance hooks. `FAKE_NPM` controls the fake `bun` and `npm` alike. `templates/public-release/test_install_workflow.py` asserts on the fenced blocks, tables and some phrases of `docs/consumer-adoption.md`, so the T2 edit there must keep it passing. No test asserts on `docs/dev-containers.md`, `docs/devcontainer-release-handoff.md` or `specification/HUMAN.md`. `bun run verify` runs them; `bun run plans:check` validates plans.
- **Web guidance:** None. **Visual reference:** None. **Domain skills:** None.
- **Assumptions requiring verification:** None.

## Technical decisions

| Decision                | Chosen approach and rationale                                                                                                                                                                                                                                                     | Rejected alternative / trade-off                                                                                                                                                      |
| ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Container setup         | The spoke starter's setup hook installs locked dependencies with Bun and then, on local `main`, runs the clone-local installer when a lock is committed. It fails setup on any refusal.                                                                                           | A manual install step after opening breaks the fresh-fork route and invites global links.                                                                                             |
| Installer trust rule    | The hook installs the workflow only when `HEAD` is attached to local `main`, the installer's default trusted ref. Elsewhere it skips that step, says how to install and succeeds (maintainer decision of 2026-12-29). `install` writes the launcher that reviewer sessions trust. | Installing on every branch lets an unreviewed branch replace the launcher or break reviewer sessions with a changed lock. Failing setup would block contributors on feature branches. |
| Dependency time limit   | `bun install --frozen-lockfile` has the same 600-second limit as `npm ci`.                                                                                                                                                                                                        | No limit lets a stalled download hang container creation.                                                                                                                             |
| Preview settings        | Integer ports and two attribute keys only. `hostRequirements` stays refused until timings justify a bounded value.                                                                                                                                                                | Accepting the whole Dev Container schema would admit host access and unreviewed behaviour.                                                                                            |
| Cut record location     | One reviewed document, `docs/v1-cut-record.md`, linked from the release record and the release handoff.                                                                                                                                                                           | Spreading records across plans would leave no single place to check holds.                                                                                                            |
| Second workflow release | The maintainer queue includes a second workflow release, cut from a `main` commit that contains this plan's merge, with its own recorded approval. The pin rollback rehearsal needs two published releases to move between (maintainer decision of 2026-12-29).                   | Rehearsing with an unpublished bundle: the installer accepts only bundle URLs of a published workflow release.                                                                        |

### Interfaces and behaviour

**Starter checker (T1).**

- `forwardPorts` is an optional list of distinct integers from 1 to 65535. Booleans, strings (including `host:port` forms), floats, duplicates and an empty list are refused.
- `portsAttributes` is an optional object. Each key is the decimal string of a port listed in `forwardPorts`. Each value is an object with only `label`, a non-empty string of at most 64 printable characters, and `onAutoForward`, one of `notify`, `openBrowser`, `openBrowserOnce`, `openPreview`, `silent` and `ignore`. Any other key, nested object or unknown port is refused with a message naming the path.
- `hostRequirements` stays refused.
- Every existing refusal and hub default is unchanged.

**Container setup (T2).** `scripts/dev/container-setup` in the spoke starter runs these steps in order and stops at the first failure with a non-zero exit:

1. If `bun.lock` is tracked: `timeout 600 bun install --frozen-lockfile`. Otherwise, if `package-lock.json` exists: `timeout 600 npm ci`, as today. A failure or timeout exits `1` with a message naming the command and the limit.
2. If `scripts/dev/workflow.lock.json` is tracked, choose by the checked-out ref:
   - **`HEAD` is attached to `refs/heads/main` and that ref resolves to a commit:** `python3 scripts/dev/install-workflow.py install`. On a non-zero exit, print one line `container-setup: workflow install failed (exit <n>); fix the lock or network access and rebuild, or use the native route in README` after the installer's own refusal, and exit with the installer's status.
   - **Anything else** (another branch, a detached `HEAD` or a clone with no local `main`): do not call the installer, leave any existing `.workflow/` untouched, print one line to stderr and continue: `container-setup: workflow install skipped, HEAD is not on local main; to install, run from a checkout of main: python3 scripts/dev/install-workflow.py install`.
3. Set `core.hooksPath` as today, then exit `0`.

Without a tracked lock, step 2 does nothing and prints nothing. The hook writes no tracked file. Running it again on a rebuild from `main` reinstalls the same pinned bundle.

**Cut record (T3).** `docs/v1-cut-record.md` has these sections. Each evidence row records `matched`, `mismatched`, `unverified` or `outstanding`, its owner and a public link or object ID.

- **Cut table:** the rows of the cut table below, each with a state.
- **Phase 1.1 evidence:** the first live release citation, the consumer lock reconciliation, the public fork result, the second workflow release and its approval, the rollback result, and the Part C readback on workflow.
- **Library publication:** authorised source commit, final tag, archive digest, approval date and approver role, owner, package name outcome and publication readback. When npm refused the unscoped name: the refused attempt, the renamed archive's new final tag and archive digest, and their separate approval date and approver role. The row for publication qualification lists its evidence: approved final tag and source, installed browser and worker results, canonical compressed archive digest, manifest, provenance, and matching GitHub and npm download bytes after publication.
- **Recorded deferrals:** exactly two rows, the governance pin and the independent gate. Each has owners, opened date, closure evidence and closed date. A closing note says that a further pre-activation publication needs a new recorded decision.
  - Governance pin, owned by the governance owner. Closure evidence: signed ratification release, full source commit, approved summary digest, reviewed adopter changes, offline and online parity and negative fixtures.
  - Independent gate, owned by the human maintainers of the conformance gate. Closure evidence: approved policy and suite pair, protected settings readback, positive and negative fork runs on the exact source, recovery and digest-bound publication rehearsal, named activation record and date.
- **Per-cut settings:** Parts A, B and C for each repository, with `PASS`, `FAIL` or `NOT RUN` and the readback date, and private vulnerability reporting for the six code repositories: `samata-ml/workflow`, `governance`, `web-ml`, `app`, `datasets` and `conformance`.
- **Contributor readiness:** one block per product repository, `web-ml` and `app`, with a row for each item that the "Outside contributions" row of the cut table requires of it, and columns for revision, pins, commands, result and architecture.
- **Document obligations:** one row per owner. `web-ml`: the projection commit that holds its revised documents, and the requalification record. `app`: the root commit that holds its revised documents. Governance: its ratified documents and boundary register. Workflow, datasets and conformance: no `VISION.md` or `ARCHITECTURE.md` is required for V1.
- **Datasets evidence:** as returned by the datasets and app owners.
  - Source: revision, default branch, tag object, peeled commit and tree.
  - Consumer: literal app dependency, lock entry, resolved object, integrity and installed metadata.
  - Prepared content: sample IDs, ordered columns, types, default target, source and prepared digests, retired IDs.
  - Rights: package, metadata, source and redistribution permissions, recorded separately.
  - Classroom use: codebook, transformation, label type and group definitions.
- **Reserved for humans:** the reserved actions, as listed under Constraints and invariants.

**Starting state (T3).** The phase 1.1 release citation is `matched`. Every other evidence row, and every cut table row including 1.1, is `outstanding`. Per-cut settings rows start as `NOT RUN`, which counts as outstanding. Both deferrals are open; their opened date stays empty until the first library publication. The record states that an outstanding or held row never completes a task or satisfies a dependency.

**Cut table (T3).** The record copies these rows, with links rewritten for `docs/`.

| Order                                      | Owner and dependency                                                                                                                                                                                                                                                   | Acceptance evidence                                                                                                                                                                                                                                                                                                                                                                             |
| ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Parallel now                               | [Governance bootstrap](../governance-repository-bootstrap.md), [repository hardening](../public-repository-hardening.md), [conformance gate](../v1-conformance-gate.md) T1 design, app and library documents and tests, datasets provenance                                     | Reviewed boundaries, corrected active text, explicit exceptions and returned owner evidence. Rehearsals use synthetic fixtures. No activation is claimed.                                                                                                                                                                                                                                       |
| 1.1 Workflow distribution                  | [Archived bundle publication](v1-workflow-bundle-publication.md), the [release record](../../../docs/workflow-release.md), [V1 sibling cuts](../v1-sibling-cuts.md). Precondition: this plan merged to `main`, then the V1 sibling cuts branch refreshed from `main` | The first live release and its approval, cited. Anonymous download, manifest, source, bundle checksum and attestation, signed image index with `linux/amd64` and `linux/arm64`: recorded as passed. Second release with its own approval, real read-only public fork, and rollback between the two releases: outstanding until V1 sibling cuts records them.                                    |
| 1.2 Library root and first npm publication | Library owner, maintainer, [V1 sibling cuts](../v1-sibling-cuts.md)                                                                                                                                                                                                       | Requalified parentless projection with the library documents applied, credential and path scan, lawful fixtures, native and installed-browser evidence, approved issue migration, protected final tag, release and exact archive qualification. Only this first separately authorised publication uses the two deferrals.                                                                       |
| Outside contributions (each target)        | Target owner, Part C and the contribution restriction below, separate from visibility                                                                                                                                                                                  | Fresh public fork, documented native route, automatic locked container install, no account or sibling checkout, focused and full verification, working commit hook and rebuild. Library: pinned Zig and Emscripten build and an example. App: application and Storybook in a browser, Firefox and WebKit. Positive and negative protected evidence before any claim of independent enforcement. |
| 2.1 Binding policy adoption                | [Governance bootstrap](../governance-repository-bootstrap.md) T1 and T2, governance owner                                                                                                                                                                                 | The ratified, signed governance `1.0.0` release: reproducible summary, signed source, rule and `REVIEW.md` mapping, no unresolved tested obligation. Offline and online checks catch missing, mismatched, redirected or locally forged pins. Merged adoption PRs in workflow (an ordinary PR outside V1 sibling cuts) and `web-ml`, then at each later cut.                                     |
| 2.2 Independent conformance                | [Conformance gate](../v1-conformance-gate.md) T1 and T2, repository hardening, human maintainers                                                                                                                                                                          | Protected public suite, compatible policy and suite pair, independent App result, live fork and exact-digest publication rehearsals, active ruleset readback and rollback. Gates later library releases and the app cut. `bun run conformance:local` registered in `web-ml`.                                                                                                                    |
| 2.3 Public app and V1                      | App owner's public release plan, approved public library, verified dataset input, independent profiles                                                                                                                                                                 | Equivalent clean root, old saved projects readable, production checks on the exact deployable assets, privacy and accessibility disposition, one protected publisher, host checks and recovery. No reliance on an untested rebuild. `bun run conformance:local` registered in `app`.                                                                                                            |
| 2.4 Datasets workflow and retirement       | Datasets owner, [V1 sibling cuts](../v1-sibling-cuts.md), [retirement procedure](../../../docs/devcontainer-retirement.md)                                                                                                                                                   | Datasets workflow and policy adoption with current provenance intact, remaining issue and citation dispositions, proved rollback and no private runtime dependency. Earlier dataset validation imposes no retrospective gate on the existing tag.                                                                                                                                               |

The record repeats the contribution restriction below its table: until independent protection is demonstrated, a target may merge only reviewed low-risk editorial changes from outside contributors, and only after it passes Part C and its contributor rehearsal (maintainer decision of 2026-12-29).

**Maintainer queue item (T3).** One open `specification/HUMAN.md` item points to the record and lists these actions in order. Each names the record section that takes its evidence.

- **1.1:**
  1. Repeat the build and the credential-free verification of the first live release on a real public fork, confirm that the fork's workflow permissions are read-only, and pull the image and bundle anonymously by their exact pins.
  2. After this plan merges, approve and publish a second workflow release from a `main` commit that contains the merge, and record its own approval.
  3. Rehearse the pin change and its revert between the two releases.
  4. Enable private vulnerability reporting on the six code repositories before the `samata-ml/.github` defaults are published, and read back Part C on workflow.
- **1.2:** Apply Part A and approve the library root push, then apply Part B. Approve the first npm publication by source commit, final tag and archive digest. If npm refuses the name, approve the renamed archive's new tag and digest separately. Apply Part C before any outside merge.
- **2.1:** With the governance owner, ratify and publish governance `1.0.0`. Merge the adoption pull requests in workflow and `web-ml`.
- **2.2:** Approve the policy and suite pair, activate the independent conformance gate and read back its ruleset.
- **2.3:** Apply Parts A to C to the app, and approve its root push and public release.
- **2.4:** Merge the datasets adoption and approve the retirement of the legacy hub.

## Specification changes

- [x] `specification/HUMAN.md` — lists each maintainer action for phases 1.1 to 2.4, including the second workflow release, and points to the cut record for its evidence; status none → open item

## Implementation tasks

The tasks are independent. An outstanding or held item in the cut record completes none of them.

### T1 — Allow reviewed preview settings in the starter checker

- **Depends on:** None
- **Risk:** needs care — the checker is the adopters' only guard against unsafe container settings.
- **Likely files:** `templates/devcontainer/check_starter.py`, `global-skills/verify-plan/scripts/test_devcontainer_contract.py`, `docs/dev-containers.md`
- **Must not touch:** `.devcontainer/`, `devcontainer/`, `templates/public-release/`, `.github/`
- **Implementation:** Add `forwardPorts` and `portsAttributes` to the allowed keys with the validation in "Starter checker (T1)". Keep `hostRequirements` and every other refusal unchanged. In "Adopting in another repository", document the two settings and say that `hostRequirements` stays refused.
- **Acceptance criteria:**
  - [x] A starter with `forwardPorts: [5173, 6006]` and `portsAttributes` giving each a `label` and an allowed `onAutoForward` passes `check`.
  - [x] Each of these is refused with a message naming the key: port `0`, port `65536`, `true`, `5173.0`, `"5173"`, `"127.0.0.1:5173"`, a duplicate port, an empty port list, an attribute for an unlisted port, an unknown attribute key, a nested object in an attribute, an empty or overlong label, an unknown `onAutoForward` value and any `hostRequirements`.
  - [x] The existing `StarterTest` cases pass unchanged, and the rendered spoke and governance starters still pass.
- **Verification:** `bun run verify` and `bun run plans:check`.
- **Progress:** [x] Completed (2026-12-30T09:32:18Z)

### T2 — Install locked dependencies and the workflow pin during container setup

- **Depends on:** None
- **Risk:** needs care — setup runs fork code paths, must fail closed on verification errors and must not let an unreviewed branch replace the reviewer launcher.
- **Likely files:** `templates/devcontainer/spoke/scripts/dev/container-setup`, `global-skills/verify-plan/scripts/test_devcontainer_contract.py`, `docs/dev-containers.md`, `docs/consumer-adoption.md`
- **Must not touch:** `templates/devcontainer/governance/`, `scripts/dev/post-create`, `templates/public-release/install_workflow.py`, `.github/`
- **Implementation:**
  - Change the spoke setup hook to the steps in "Container setup (T2)". The governance starter keeps its hook, because governance pins no workflow bundle.
  - Update the adopter checklist and "Dev Container adoption": the adopter commits the installer copy and lock as in "Clone-local workflow install", and setup then installs automatically on local `main`. Rollback reverts the source, bundle and image pins together in one commit.
  - Document the trust rule in `docs/dev-containers.md` and in "Set up" step 4 of `docs/consumer-adoption.md`: when setup installs, when it skips, why, and the command to run from a checkout of `main`.
  - Test the real hook in a temporary clone. Put fake `bun`, `npm` and `timeout` on `PATH`, keep the real `python3`, and commit a stub `scripts/dev/install-workflow.py` that logs its arguments, writes a marker under the ignored `.workflow/` and exits with a chosen status.
- **Acceptance criteria:**
  - [x] On local `main`, a tracked `bun.lock` runs `bun install --frozen-lockfile` under `timeout 600`, and a tracked workflow lock then runs the stub installer once with exactly the argument `install`.
  - [x] On local `main`, an installer exit of `1` makes setup exit `1`, and an exit of `2` makes it exit `2`. Each prints the one-line failure message after the installer's output.
  - [x] A failing or timed-out dependency install makes setup exit `1` before the installer runs.
  - [x] With `HEAD` on another branch while local `main` exists, setup installs dependencies, does not call the installer, leaves an existing `.workflow/` unchanged, prints the one-line skip message and exits `0`.
  - [x] With a detached `HEAD`, including one at the commit of `main`, the outcome is the same.
  - [x] In a clone without local `main`, the outcome is the same, and a clone that has no `.workflow/` gains none.
  - [x] Without a tracked `scripts/dev/workflow.lock.json`, the installer is not called and no skip message is printed. Without `bun.lock`, the existing `npm ci` behaviour is unchanged.
  - [x] Running setup twice leaves tracked files, the index and refs unchanged.
  - [x] `docs/dev-containers.md` and `docs/consumer-adoption.md` both state the trust rule and the command for a checkout of `main`.
- **Verification:** `bun run verify` and `bun run plans:check`.
- **Progress:** [x] Completed (2026-12-30T09:54:26Z)

### T3 — Create the cut record and align the release documents

- **Depends on:** None
- **Risk:** needs care — the record is where holds and deferrals become visible.
- **Likely files:** `docs/v1-cut-record.md`, `docs/workflow-release.md`, `docs/devcontainer-release-handoff.md`, `docs/dev-containers.md`, `specification/HUMAN.md`
- **Must not touch:** `specification/plans/archive/`, `templates/`, `.github/`
- **Implementation:**
  - Create `docs/v1-cut-record.md` with the sections in "Cut record (T3)", the rows in "Cut table (T3)" and the states in "Starting state (T3)". Fill the phase 1.1 release citation from the release record. Link [V1 sibling cuts](../v1-sibling-cuts.md) as the plan that records the cuts.
  - In `docs/workflow-release.md`, keep the live evidence and link the record's outstanding phase 1.1 checks.
  - In the release handoff's "Gates before release", say that the publish gate passed with the first live release and that the anonymous fork gate remains pending. Link the record from its "Cut order", and correct the statement there that a later release adds the image, because the first live release included it.
  - Replace "No public image is published yet" and "No image or bundle is published yet" in `docs/dev-containers.md`, and "No image, bundle or pin is public yet" in `docs/devcontainer-release-handoff.md`. Cite the first live release in `docs/workflow-release.md`, say that adopters take the digest from its `release-manifest.json`, and keep the rule that no placeholder is committed as a digest. Say that the release proves no container readiness, contributor readiness or activation.
  - Add the one item in "Maintainer queue item (T3)" to `specification/HUMAN.md`.
- **Acceptance criteria:**
  - [x] The record contains every section and the cut table, with the phase 1.1 release, commit and image index digest matching the release record exactly.
  - [x] Only the phase 1.1 release citation is `matched`. Every other row is `outstanding`, or `NOT RUN` in the settings section, and the record says that such a row never completes a task or satisfies a dependency.
  - [x] The deferral table has exactly two rows, both open, and the note on further publications.
  - [x] The three stale statements are gone, and their replacements cite the first live release.
  - [x] No document claims container readiness, contributor readiness, activation or release authority from the published bundle.
  - [x] The `specification/HUMAN.md` item is open, lists the actions of phases 1.1 to 2.4 and points to the record. It includes the second workflow release, cut from a `main` commit that contains this plan's merge, with its own recorded approval, before the pin rollback rehearsal.
  - [x] The record contains no private path, private review identifier or credential.
- **Verification:** `bun run verify` and `bun run plans:check`. Read the record against the release record.
- **Progress:** [x] Completed (2026-12-30T10:13:27Z)

## Verification and definition of done

- [x] All task acceptance criteria met.
- [x] `bun run verify` and `bun run plans:check` pass with no new failures.
- [x] Type-check, lint, and build checks pass; the staged-file hook and landing gate enforce formatting.
- [x] Privacy and security checks: no record holds private paths, private review identifiers or credentials, and no task applied a setting or published anything.
- [x] Script standards: SCRIPT-01, SCRIPT-02, SCRIPT-05 and SCRIPT-07 hold for the checker and the setup hook. SCRIPT-03, SCRIPT-04 and SCRIPT-06 do not apply, because neither selects, caches or repeats checks.
- [x] Every item under _Specification changes_ is ticked, and specifications match the implemented code.
- [x] No unintended changes outside the tasks' likely files.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** A contributor whose container first opens on a feature branch gets no workflow install until they run the installer from a checkout of `main`. The skip message and both documents say so.
- **Non-blocking:** `docs/devcontainer-retirement.md` line 20 still says a prerequisite is "Retained for agent sessions until that is published", referring to the bundle. It belongs to the retirement procedure, which V1 sibling cuts applies at phase 2.4, so this plan leaves it unchanged.
- **Non-blocking:** The cut table rows come from V1 sibling cuts at `afc6a5b`, which owns them. If it changes a row again before this plan closes, the maintainer decides which plan carries the fix. After closure, V1 sibling cuts updates the record.

## Escalations

None.

## Review fixes

None.
