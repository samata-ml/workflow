# GitHub pull request verification and integration evidence

**Status:** ready | **Updated:** 2026-12-20T21:12:15Z
**Authors:** Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | **Created:** 2026-11-15T13:42:27Z
**Verified by:** Claude Code (claude-opus-5-5) | **Verified:** 2026-12-20T21:12:15Z | **Verification:** approved
**Verified hash:** sha256:2d71c7e84392a79b6d16bc87ac8f3f4227c525c684ab7cc19e3cedd8f893f751
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/github-pull-requests-and-ci.md](history/github-pull-requests-and-ci.md)

## Goal

**Current behaviour:** The private workflow relies on local branch ancestry, recorded integration and task/closure wrappers. The repository has no `.github/` directory, no `CODEOWNERS`, no workflow YAML and no maintainer list. `bun run verify` discovers tests only under `global-skills/*/scripts/` and `templates/public-release/`.

**Target behaviour:** Repositories can verify fork PRs without credentials, enforce static checks and a DCO that a PR cannot edit or skip, and reproduce the evidence for every merge from an independent clone with no network access.

**Why:** Contributors get ordinary GitHub PRs, with review and integration evidence that survives branch deletion.

## Scope

**In scope**

- Read-only PR CI for the hub and caller examples, a template lint, the phase-1 static workflow (hidden Unicode, immutable pins, `zizmor`, DCO), `CODEOWNERS` and `MAINTAINERS` for the check surface, the merge-evidence grammar and its offline verifier, and the content of the PR/CI rulesets in Part C of `docs/repository-settings-baseline.md`.
- A new registered test runner and verifier command, and a maintainer-run rehearsal recorded in `specification/HUMAN.md`.

**Out of scope**

- App Cloudflare deployment, publishing workflows ([v1-workflow-bundle-publication.md](v1-workflow-bundle-publication.md)), shared issue and PR form copy ([community-health-templates.md](community-health-templates.md)), the public repository cut, a general-purpose CI generator and a replacement for private Git wrappers.
- The settings audit command and the settings outside Part C's PR/CI rows, which [public-repository-hardening.md](public-repository-hardening.md) owns; the wording of the DCO policy, which governance owns once published; the governance verifier itself.
- Applying any setting, pushing, adding remotes or creating repositories: those are maintainer actions.

**Constraints and invariants**

- Preserve local verification, `git:land` and closure for private preparatory work. Reuse `global-skills/` code only by import; do not change its behaviour.
- Implement in `samata-ml/workflow` (this repository). In phase 1 of the V1 cut repositories have no governance lock or conformance check; phase 2 adds both through ordinary PRs.
- Untrusted code runs only under `pull_request`, with `permissions: {}` at workflow level, job-level read permissions only, no secrets other than the read-only `GITHUB_TOKEN`, no `pull_request_target` or `workflow_run`, no self-hosted runners, `persist-credentials: false` on every checkout and cache restore only. Dependency installs are lockfile-strict with lifecycle scripts disabled. A run that collects zero tests, or whose checker crashes or times out, fails.
- Static checks never execute contributor code: they read the PR's files as data and run only hub scripts fetched at the hub's own pinned commit.
- A DCO is required (maintainer decision of 2026-12-19). The exemption rule is the maintainer decision of 2026-12-20 recorded under Technical decisions. Agents never add a `Signed-off-by:` trailer.
- Changes to the check surface need a code-owner review, which the maintainer may bypass on their own PRs only through the logged ruleset bypass (maintainer decision of 2026-12-20).
- All hub scripts use the Python standard library only. Local tests never need network access, GitHub credentials or `zizmor`.

## Required reading

- `docs/WORKFLOW.md` §What agents do with Git, and what you do (L57) — the private lane this plan must leave unchanged.
- `docs/repository-settings-baseline.md` Part C (L32–L40) — the rows T2 extends.
- `docs/script-standards.md` L11–L17 — SCRIPT-01–07.
- `global-skills/verify-implementation/scripts/fix_provenance.py` L109–L110, `global-skills/verify-plan/scripts/plan_structure.py` L148–L179 (`scope_rules`) and `global-skills/implement/scripts/task_gate.py` L294–L299 (`path_matches`) and L535–L555 (`check_scope`, the semantics T3 mirrors) — the subject grammar and scope rules T3 imports.
- `templates/public-release/run_release_tests.py` — the runner pattern T1 copies.
- [governance-repository-bootstrap.md](governance-repository-bootstrap.md) L61 — the lock file's `commit` field.

## Codebase context

- **Relevant specifications:** `docs/repository-settings-baseline.md` Part A L16 sets fork approval to `all_external_contributors`; Part C L38–L39 requires code-owner review and an organisation `workflows` rule for the hub's static workflow. [v1-conformance-gate.md](v1-conformance-gate.md) L112 states its static stage supersedes this plan's required workflow when conformance activates. [community-health-templates.md](community-health-templates.md) L24 and L72 plan `.github/PULL_REQUEST_TEMPLATE.md` with the `PASS`/`FAIL`/`NOT RUN` matrix. The governance plan names its pin file `governance.lock.json` (L61, fields `repository`, `commit`, `summaryPath`, `sha256`) but also `governance.lock` (L46).
- **Relevant implementation:** `package.json` L23 `"verify": "bun run skills:test && bun run release:test && bun run plans:check"`; L17 and L20 define the two runners. `global-skills/verify-plan/scripts/run_skill_tests.py` L12–L17 discovers `global-skills/*/scripts/test_*.py` and fails on zero tests (L26); `templates/public-release/run_release_tests.py` L11–L18 discovers its own directory and fails on zero tests. `task_gate.py` L535 `def check_scope(plan: Path, text: str, tid: str) -> tuple[str, list[str]]`. `fix_provenance.py` L109–L110 subject grammar `(T[1-9]\d*|R[1-9]\d*|plan|review|closure|amend): \S`; `close_plan.py` L64 uses `fix_provenance.subject_pattern(slug)`. `package.json` pins `prettier` 3.10.1 with `package-lock.json`.
- **Tests and commands:** `bun run verify`, `bun run plans:check`. Reuse `global-skills/implement/scripts/test_task_gate.py`, `global-skills/verify-implementation/scripts/test_close_plan.py` and `global-skills/verify-implementation/scripts/test_fix_provenance.py` unchanged as the private-lane regression suite.
- **Web guidance:** None — repository tooling.
- **Visual reference:** None.
- **Domain skills:** None.
- **Assumptions requiring verification:** Whether Team-plan organisation rulesets can require a workflow, and which context exposes a ruleset-required workflow's own commit; T2 checks GitHub's documentation and applies the stated fallback if either fails.

## Technical decisions

| Decision                   | Chosen approach and rationale                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Rejected alternative / trade-off                                                                                                          |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| History                    | GitHub merge commits only; disable squash, rebase and auto-merge; keep linear history off. The verifier checks both parents against the recorded base and head.                                                                                                                                                                                                                                                                                                                                                    | Squash or rebase changes the reviewed task IDs.                                                                                           |
| Tooling location and tests | Hub scripts, templates and their tests live in `templates/github/`. A new runner `templates/github/run_github_tests.py` copies the release runner (own directory, `test_*.py`, zero tests fails). `package.json` gains `github:test` and `github:verify`; `verify` becomes `bun run skills:test && bun run release:test && bun run github:test && bun run plans:check`. Both commands are added to AGENTS.md Verification Commands.                                                                                     | Top-level `scripts/github/` or `tests/` are not discovered by any runner.                                                                 |
| Static checks              | Hub workflow `.github/workflows/static-checks.yml` with jobs `unicode`, `pins`, `zizmor` and `dco`, named `static-checks-unicode`, `static-checks-pins`, `static-checks-zizmor` and `static-checks-dco`. It checks out the PR head as data and runs hub scripts from the hub's pinned commit. Required through an organisation ruleset `workflows` rule pinned by full SHA. `zizmor` is installed with `pip install --require-hashes --only-binary :all: -r <hub-scripts checkout>/templates/github/requirements-static.txt`. The requirements file is read from the hub-scripts checkout, never the PR checkout; wheels only, so no source build runs. It pins an exact version with hashes: the newest release at least 14 days old when T2 starts, and no older than 1.25.0. In ruleset mode the organisation `workflows` rule is the enforcement. `pr-checks` lists only repository-native checks (`verify`) as required status checks, so a same-named check from a PR-edited workflow cannot satisfy it. The `static-checks-*` names remain evidence rows. The hub is itself a ruleset target. Its ordinary `pull_request` run of its own copy of `static-checks.yml` is informational and never a required status check.                                           | A check in each repository's own workflow could be changed by the PR it judges.                                                           |
| Static-check fallback      | If GitHub's documentation shows Team-plan organisation rulesets cannot require a workflow, the fallback applies. `static-checks.yml` also carries a `workflow_call` trigger, which T2 adds in both modes. Each repository copies `templates/github/callers/static-checks.yml`, whose single job `hub` calls `samata-ml/workflow/.github/workflows/static-checks.yml@<full SHA>`. GitHub reports the called jobs as `hub / static-checks-unicode`, `hub / static-checks-pins`, `hub / static-checks-zizmor` and `hub / static-checks-dco`; those names go in `pr-checks` as required status checks and in `templates/github/pr-evidence.fallback.json`. Part C records the residual risk, and the outside-contributor approval gate (Part A L16) is the control: the maintainer inspects any PR that changes `.github/workflows/` before approving its run. T2 records which mode applies in Part C.                                                                                                        | Stopping the plan until an Enterprise plan exists.                                                                                        |
| Hidden Unicode             | Scan lines added in `base...head` (from the merge base) of every UTF-8 text file. Flag `Cc` except tab, LF and CR; all `Cf` (including U+200B–U+200F, U+202A–U+202E, U+2060–U+2064, U+2066–U+2069, U+FEFF); tag characters U+E0000–U+E007F; variation selectors U+FE00–U+FE0F and U+E0100–U+E01EF. In `*.md` files only, U+200D and U+FE0F are allowed so ordinary emoji pass. Files containing NUL or not valid UTF-8 are reported as skipped binary, not failed.                                                                    | Allowing emoji joiners everywhere hides zero-width content in code.                                                                       |
| Immutable pins             | In every changed `.github/workflows/*.yml`, `.github/workflows/*.yaml`, `action.yml` and `action.yaml`, each `uses:` is a local `./` path, `owner/repo[/path]@<40 hex>`, or `docker://…@sha256:<64 hex>`; each `image:` value is `…@sha256:<64 hex>`. Line-based parsing with the standard library.                                                                                                                                                                                                                 | Tags and branches can move after review.                                                                                                  |
| DCO exemption              | The PR opener's login comes from the event payload (`github.event.pull_request.user.login`), which a contributor cannot forge. The maintainer list is `.github/MAINTAINERS` read from the PR's base SHA, so a PR cannot add itself. A commit is exempt only when the opener is listed **and** the commit's author email (case-insensitive) belongs to any listed maintainer, not necessarily the opener. That is the maintainer's 2026-12-20 wording, "a listed maintainer's". Every other commit needs a trailer exactly `Signed-off-by: <author name> <<author email>>` matching the commit's author name and email. | Author-email-only exemption is forgeable; signed-commit exemption needs the maintainer's key in sandboxed agent sessions.                  |
| DCO merge commits          | A commit with more than one parent is skipped only when the GitHub API reports `verification.verified: true` and its committer email is `noreply@github.com` (GitHub's web-flow key). Any other merge commit is checked like an ordinary commit.                                                                                                                                                                                                                                                                    | Skipping every merge commit lets a contributor craft one to avoid sign-off.                                                               |
| Check surface ownership    | `CODEOWNERS` covers `.github/`, `AGENTS.md`, `CLAUDE.md`, `.mcp.json`, `.claude/`, `.codex/`, `.gemini/`, `package.json`, `package-lock.json`, `.githooks/`, `templates/`, `global-skills/`, `scripts/`, and every test path (`test_*.py`, `*.test.*`, `tests/`, `test/`). Owning every test file covers test deletion, which `CODEOWNERS` cannot express on its own.                                                                                                                                 | A deletion-detecting check would need the reviews API and a re-run on approval.                                                           |
| Code-owner deadlock        | Two repository rulesets on the default branch. Ruleset `pr-checks`: PR required with `required_approving_review_count: 0`, merge commit only, up-to-date branch, required status checks, resolved conversations, no bypass actors. Ruleset `code-owners`: PR rule with `require_code_owner_review: true` and `required_approving_review_count: 0`, maintainer as bypass actor in `pull_request` (PR-only) mode. Every bypass is logged by GitHub and recorded as `Code-Owner-Review: bypassed by <login>: <reason>`.                                                                                   | Notify-only ownership leaves outside PRs unprotected; a second approval account is unavailable.                                           |
| Evidence location          | The merge commit message carries the evidence as its final paragraph. The maintainer merges with `gh pr merge <n> --merge --match-head-commit <head> --body-file <evidence>`. Evidence survives branch deletion and is verifiable from any fresh clone with no network or token (maintainer decision of 2026-12-20).                                                                                                                                                                                                | A PR body needs the API and can be edited; a committed file cannot name the head that contains it.                                        |
| Required-check list        | `.github/pr-evidence.json` read from the merge's first parent (the base), so a PR cannot drop rows: `{"version": 1, "required_checks": [...], "optional_checks": [...]}`. Required checks must be `PASS`; optional checks may be `PASS` or `NOT RUN` with a reason; `FAIL`, a missing row, a duplicate row or an unlisted name fails.                                                                                                                                                                                 | Taking the list from the head lets the PR under review remove a check.                                                                    |
| Supersession and ownership | When conformance activates for a repository, [v1-conformance-gate.md](v1-conformance-gate.md) L112 supersedes `static-checks.yml` for it; this plan does not build that transition. This plan owns the PR/CI rows of Part C; public-repository-hardening owns the rest of the baseline and its audit. Community templates own the PR body's matrix and use this plan's check names and vocabulary.                                                                                                                      | Duplicating the baseline in a second document.                                                                                            |

### Interfaces and behaviour

**`.github/MAINTAINERS`** — UTF-8; blank lines and lines starting with `#` ignored; every other line is `<github-login> <email> [<email> …]`, separated by single spaces. A malformed line is an input error. A missing file at the base SHA means no one is exempt.

**`templates/github/dco_check.py`** — `python3 templates/github/dco_check.py --base <sha> --head <sha> --opener <login> --maintainers <file-or-> [--merge-verification <json>]`. It runs in a `fetch-depth: 0` checkout of the PR head. The commit list is `git rev-list <base>..<head>` from local Git objects, and author name, email and message come from `git log`. Nothing is read from the pulls commits API, which stops at 250 commits. For each merge commit (`git rev-list --merges <base>..<head>`), the workflow fetches `gh api repos/{owner}/{repo}/commits/<sha>` and writes a JSON object to `--merge-verification`, mapping the SHA to `{"verified": <commit.verification.verified>, "committer_email": <commit.committer.email>}`. A merge absent from that map is checked like an ordinary commit. The workflow writes `MAINTAINERS` from `git show <base-sha>:.github/MAINTAINERS` and passes `-` for a missing file. Trailers are read from the commit message's final paragraph. A missing base or head object is an input error. Prints one `PASS|SKIP|FAIL <short-sha>: <reason>` line per commit, then `RESULT: PASS|FAIL`. Exit 0 pass, 1 any failure, 2 input error.

**`templates/github/static_check.py`** — subcommands `unicode --base <sha> --head <sha>`, `pins --base <sha> --head <sha>` and `zizmor --base <sha> --head <sha> [--zizmor <path>]`, all run inside a checkout of the PR head with `fetch-depth: 0`, so the base commit is present. They read Git objects only, and a missing base object is an input error. Changed files and added lines are taken from the merge base, `git diff <base>...<head>` (three dots), so changes the base branch made after the PR branched off are not reported against the PR. `zizmor` runs as `zizmor --offline --no-config --no-ignores <files>` on the changed workflow files, meaning `.github/workflows/*.yml`, `.github/workflows/*.yaml`, `action.yml` and `action.yaml` at any depth. So no `zizmor.yml`, `.github/zizmor.yml` or `# zizmor: ignore[...]` comment the PR adds can silence a finding; those flags need zizmor 1.25.0 or later. When no such file changed, the subcommand prints `PASS zizmor: no workflow files changed` without starting zizmor. A missing executable, a crash, a timeout (300 s) or any finding fails. `unicode` also checks every changed path name for the same character classes, with no Markdown exception. Output and exit codes are as for `dco_check.py`.

**Merge evidence** — the merge commit message's final paragraph, keys in this order, one per line, values without `@` prefixes:

```text
PR-Evidence: v1
Repository: <owner>/<repo>
Pull-Request: <number>
Issue: #<number> | none
Plan: <repository-relative plan path> <verified hash> | none
Base: <40 hex>
Head: <40 hex>
Governance-Pin: <40 hex> | not yet adopted
Review: <agent product> (<model>) at <40 hex>
Code-Owner-Review: approved by <login> | bypassed by <login>: <reason> | not required
Check: <name> PASS <url>
Check: <name> FAIL <url>
Check: <name> NOT RUN: <reason>
```

At least one `Review:` line and one `Check:` line are required; `NOT RUN` requires a non-empty reason. Check names may contain spaces and `/`, so a `Check:` value is parsed as follows:

- If it contains ` NOT RUN: `, the name is the text before the first occurrence and the reason the text after it.
- Otherwise the last space-separated token is the URL and the token before it the status (`PASS` or `FAIL`); the rest is the name.

Names are compared exactly after trimming surrounding whitespace. `approved by` records the maintainer's own statement: GitHub enforced the review at merge time, and the offline verifier checks only that the login is listed.

**`templates/github/verify_merge.py`** (`bun run github:verify <command>`), reading local Git objects only, with subprocess timeouts:

- `candidate --base <sha> --head <sha> --evidence <file>` before merge.
- `merge <sha> [--ref <ref>]` for one merge commit; `--ref` defaults to `main`.
- `history --since <sha> [--ref <ref>]` for every first-parent commit after the activation commit `<sha>`, which is the bootstrap exception.

Each prints one `PASS|FAIL <check>: <detail>` line and then `RESULT: PASS|FAIL`; exit 0 pass, 1 verification failure, 2 usage or input error (unknown object, unreadable file, Git failure). Rules:

1. The evidence parses under the grammar; `Base` and `Head` equal the arguments (candidate) or the merge commit's first and second parents (merge, history).
2. `Base` is an ancestor of `Head` (up-to-date branch). For merges: exactly two parents, tree of the merge equals tree of `Head`, and the merge is on `git rev-list --first-parent <ref>`.
3. Every `Review:` SHA equals `Head`; otherwise the review is stale.
4. Check rows match `.github/pr-evidence.json` at `Base` as decided above. If that file is missing or malformed at `Base`, the verification fails (exit 1, `FAIL required-checks`); the activation commit must contain it.
5. `Governance-Pin` equals `commit` in `governance.lock.json` at `Head` when that file exists, and is `not yet adopted` otherwise.
6. `Code-Owner-Review`: `approved by` and `bypassed by` logins are listed in `.github/MAINTAINERS` at `Base`. If that file is missing at `Base`, both forms fail. `not required` holds only when no path changed in `Base..Head` matches the `CODEOWNERS` file at `Base`, taking the first of `.github/CODEOWNERS`, `CODEOWNERS` and `docs/CODEOWNERS` as GitHub does. With none present, no path is code-owned. Matching uses GitHub's `CODEOWNERS` syntax, which has no `!` or `[`:
   - a leading `/` anchors to the repository root, and a pattern with no `/` at its start or middle matches at any depth;
   - a trailing `/` matches a directory;
   - `*` excludes `/`, and `**` crosses it;
   - the last matching line wins, and a matching line with no owners leaves the path unowned.

   Fixtures cover each of these rules.
7. With `Plan:` set, the plan file at `Head` carries that `Verified hash`, and the commits in `git rev-list Base..Head` are checked in two groups:
   - **Update merges.** A commit with two parents passes only if its second parent is reachable from `Base` (it brings in default-branch history only) and its tree equals `git merge-tree --write-tree <parent1> <parent2>` (a clean merge with no extra change; Git 2.38 or later). Its subject and scope are not checked. This covers GitHub's "Update branch" merges. Any other merge, including one with conflict resolution, fails with `FAIL update-merge`, and the contributor rebases instead. A commit with more than two parents fails.
   - **Single-parent commits.** Each subject must match `fix_provenance.subject_pattern(<slug>)`. For each `T{n}` or `R{n}` commit, its changed paths (`git diff-tree --no-commit-id --name-only -r <sha>`) are checked against `plan_structure.scope_rules(<plan text at Head>, <id>)` using `task_gate.path_matches`, which mirrors the local gate (`task_gate.check_scope`, L545–L552). A path matching a deny entry (the task's or the plan-wide Must not touch) fails with `FAIL scope`. A path outside the likely entries, other than the plan file, its history sidecar and `specification/plans/README.md`, prints `WARN scope: <path> outside Likely files` and does not fail. An unknown task or review-fix ID (`ValueError` from `scope_rules`) fails.
   - `<slug>` is the plan path's filename without `.md` (for example `github-pull-requests-and-ci`).
   - `global-skills/create-plan/scripts` (for `request_records`, imported by `fix_provenance.py` L21–L23), `global-skills/verify-plan/scripts`, `global-skills/verify-implementation/scripts` and `global-skills/implement/scripts` are inserted on `sys.path` first, so that the modules' sibling imports resolve. The three modules are then loaded by path with `importlib`, as `close_plan.py` L17–L19 and `test_task_gate.py` L20–L30 do, and are not modified. With `Plan: none`, no subject or scope check runs.
8. `history` fails any first-parent commit after `--since` that is not a merge carrying valid evidence. That detects direct pushes and rewritten history.

## Specification changes

- [ ] `specification/README.md` links the pull request and merge-evidence section of `docs/WORKFLOW.md` and keeps its existing index and citations.
- [ ] `docs/repository-settings-baseline.md` Part C states the `pr-checks` and `code-owners` rulesets, merge-commit-only merging, `.github/MAINTAINERS`, `.github/pr-evidence.json`, the static-check mode in force (ruleset or fallback), the pinned `zizmor` version, the `HUB_SCRIPTS_SHA` and ruleset-pin sequence, and the requirement that the hub repository be public or have Actions access granted to the organisation's repositories, so ruleset-required workflows can be read.
- [ ] `specification/HUMAN.md` holds the item "PR/CI rehearsal (github-pull-requests-and-ci)" with the evidence form below.

## Implementation tasks

### T1 — Register GitHub tooling tests and fork-safe PR workflows

- **Depends on:** None
- **Risk:** needs care — workflow trigger and permission mistakes expose credentials
- **Likely files:** `templates/github/`, `.github/workflows/verify.yml`, `package.json`, `AGENTS.md` — Verification Commands only; `CLAUDE.md` is a symlink to it
- **Must not touch:** `global-skills/`, `templates/public-release/`, `specification/plans/archive/`, `specification/plans/fix-authorisations/`, `.github/workflows/static-checks.yml` — T2 owns it
- **Implementation:** Add `templates/github/run_github_tests.py` copying the release runner's discovery and zero-test failure, and register `github:test` and the extended `verify` in `package.json` and AGENTS.md. Add `.github/workflows/verify.yml` for the hub. Trigger `pull_request` and `push` to `main`, workflow-level `permissions: {}`, job `verify` with `contents: read`. Checkout with `persist-credentials: false` and `fetch-depth: 0`, so that T2's ancestry test of `HUB_SCRIPTS_SHA` has the full history; Bun, Node and Python pinned by exact version through actions pinned by full SHA; `npm ci --ignore-scripts`; `bun run verify`. Add caller examples `templates/github/callers/library-verify.yml` and `templates/github/callers/app-verify.yml` using the same rules, with placeholders for the repository's own native commands. Add `templates/github/lint_workflows.py` (standard library), run by tests over every YAML file under `.github/workflows/` and `templates/github/`. Those directories hold only YAML that should pass: the tests build each deliberately broken fixture in a temporary directory or as a string in test code, so the repository-wide lint never trips over a fixture. It rejects `pull_request_target`, `workflow_run`, a missing or non-empty workflow-level `permissions`, any job permission other than `read` or `none`, a checkout without `persist-credentials: false`, `self-hosted` runners, `actions/cache` other than `actions/cache/restore`, `secrets.` other than `secrets.GITHUB_TOKEN`, and any `uses:` failing the pin rule. Apply SCRIPT-01 (pinned runtimes, frozen install), 02 (stable job names and CLI), 03 (`verify` covers the new suite), 05 (bounded processes), 06 (one result per check) and 07 (read-only fork verification). SCRIPT-04 is N/A: no artefacts are shared.
- **Acceptance criteria:**
  - [ ] `bun run github:test` discovers `templates/github/test_*.py`, fails when none exist, and `bun run verify` runs it.
  - [ ] The lint test passes on `verify.yml` and both caller examples, and each rejection rule above fails a fixture that violates only that rule.
  - [ ] Existing `skills:test`, `release:test` and `plans:check` results are unchanged.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

### T2 — Static checks, DCO, check-surface ownership and settings

- **Depends on:** T1
- **Risk:** needs care — DCO identity rules and Unicode classes are security boundaries
- **Likely files:** `templates/github/`, `.github/workflows/static-checks.yml`, `.github/CODEOWNERS`, `.github/MAINTAINERS`, `.github/pr-evidence.json`, `docs/repository-settings-baseline.md`, `specification/HUMAN.md`
- **Must not touch:** `global-skills/`, `templates/public-release/`, `.github/workflows/verify.yml`, `specification/plans/archive/`, `specification/plans/fix-authorisations/`
- **Implementation:** Implement `static_check.py` and `dco_check.py` to the interfaces above, `templates/github/requirements-static.txt`, and `.github/workflows/static-checks.yml` with jobs `unicode`, `pins`, `zizmor` and `dco`. It has two triggers: `pull_request`, and `workflow_call` for the fallback mode. Add the fallback caller `templates/github/callers/static-checks.yml`, pinned to the all-zero placeholder SHA that the adopting maintainer replaces with a published hub commit, and `templates/github/pr-evidence.fallback.json`, listing `verify` and the four `hub / static-checks-*` names. The `dco` job gets `contents: read` and fetches only merge-commit verification from the API, as described above. Every job checks out the PR head as data with `fetch-depth: 0`, and fetches the hub scripts at the hub commit chosen as follows:
  - **Primary:** `github.job_workflow_sha`, but only if GitHub's documentation shows it is set for ruleset-required workflows. It is documented for reusable workflows and is expected to be unavailable here; T2 records the finding.
  - **Fallback:** a constant `HUB_SCRIPTS_SHA` in the workflow. T2 commits it as the placeholder `0000000000000000000000000000000000000000`. Every job's first step fails closed with `FAIL hub-scripts: HUB_SCRIPTS_SHA not set` while the placeholder stands. T2 never writes a real SHA, because `git:land` rebases and the public cut rewrites history, so a SHA recorded during implementation may not survive onto the default branch. The maintainer sets the constant through an ordinary PR, only after the scripts commit is on the published default branch, and then updates the organisation ruleset's workflow pin to that PR's merge commit. Part C and the `specification/HUMAN.md` item record this sequence. Script updates repeat it: merge the scripts, then bump the constant, then bump the ruleset pin. Add `templates/github/CODEOWNERS`, `templates/github/MAINTAINERS` and `templates/github/pr-evidence.json` as templates. Add the hub's own `.github/CODEOWNERS` covering the surface above with the maintainer as owner, a `.github/MAINTAINERS` stub whose single entry is a `# TODO(maintainer): <login> <email> …` comment, and `.github/pr-evidence.json` listing `verify`, `static-checks-unicode`, `static-checks-pins`, `static-checks-zizmor` and `static-checks-dco` as required. Every job sets an explicit `name:` equal to its listed check name, so GitHub's check-run name, the required-status-check name in the ruleset and the evidence `Check:` name are one string. The rehearsal records the observed check-run names and fails a case on any difference. Check GitHub's documentation for `pull_request_target` defaults, Team-plan organisation `workflows` rules and the workflow-commit context. Record each result, with URL and date, and the mode in force in Part C, then extend Part C as listed under Specification changes. Add the `specification/HUMAN.md` rehearsal item: the maintainer fills in `.github/MAINTAINERS`, then on a disposable organisation repository with a fork applies Part C and opens one PR per case. Before the cases, the maintainer sets `HUB_SCRIPTS_SHA` and the ruleset pin as described above, and records both SHAs in the item. The cases are a clean change, template injection, a bidirectional override, a tag character, an unpinned action, an unpinned image, an unsigned outside commit, an exempt maintainer PR, a maintainer PR carrying a non-maintainer commit, a check-surface change without approval, a bypassed maintainer PR and a crashing check. Evidence is one dated row per case: case, PR URL, expected result, observed result, maintainer login. Cite SCRIPT-01, 02, 05, 06 and 07; SCRIPT-03 is met through `github:test` in `verify`; SCRIPT-04 is N/A.
- **Acceptance criteria:**
  - [ ] Fixture repositories built in temporary directories show that `unicode` fails each listed character class in added lines, passes U+200D and U+FE0F only in `*.md`, ignores unchanged lines, and reports NUL or non-UTF-8 files as skipped.
  - [ ] `pins` fails a tag-pinned action, a branch-pinned reusable workflow and a tag-only image, and passes local paths, full SHAs and digests.
  - [ ] With a fake executable, `zizmor` fails on findings, a crash, a timeout and a missing executable, and passes on a clean exit.
  - [ ] The fake executable records its arguments. They include `--offline`, `--no-config` and `--no-ignores` and only the changed workflow paths, including in a fixture where the PR adds `zizmor.yml`, `.github/zizmor.yml` and a `# zizmor: ignore[...]` comment. With no changed workflow file, the fake is never started and the subcommand passes. The requirements file path used by the workflow is under the hub-scripts checkout.
  - [ ] `unicode` fails a changed path whose name contains a bidirectional override, even in a `*.md` file.
  - [ ] The lint test passes on `templates/github/callers/static-checks.yml`, which pins the hub workflow by full SHA.
  - [ ] `dco_check.py` passes a matching trailer and fails a trailer whose name or email differs, a trailer outside the final paragraph and a missing trailer. Exemption needs a listed opener and a listed author email: a listed opener with a non-maintainer author still fails, and an unlisted opener with a maintainer author email still fails. A listed opener with a commit authored under a different listed maintainer's email passes. A missing `MAINTAINERS` exempts no one. A verified web-flow merge is skipped, and an unverified merge, one committed by another email, or one missing from `--merge-verification` is checked. In a fixture with more than 250 commits whose last commit lacks a sign-off, the check fails. That shows the commit list comes from `git rev-list`, not the capped API.
  - [ ] In a fixture where the base branch changed a file after the PR branched off, `unicode` and `pins` report only the PR's own changes (three-dot diff).
  - [ ] The lint test from T1 passes on `static-checks.yml`, and no step in it executes a file from the PR checkout.
  - [ ] A `github:test` case reads `HUB_SCRIPTS_SHA` from `static-checks.yml`. It passes when the value is the all-zero placeholder, or a 40-hex SHA that `git merge-base --is-ancestor <sha> HEAD` confirms, and fails for any other value. A separate case shows the placeholder guard step exits non-zero.
  - [ ] Part C and `specification/HUMAN.md` contain the items listed under Specification changes.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

### T3 — Merge-evidence verifier

- **Depends on:** T2
- **Risk:** needs care — fresh-clone replay and ancestry rules
- **Likely files:** `templates/github/`, `package.json`, `AGENTS.md` — Verification Commands only, `docs/WORKFLOW.md`, `specification/README.md`
- **Must not touch:** `global-skills/`, `templates/public-release/`, `.github/`, `specification/plans/archive/`, `specification/plans/fix-authorisations/`
- **Implementation:** Implement `templates/github/evidence.py` (the grammar parser) and `templates/github/verify_merge.py` to the interfaces and rules above. Import `subject_pattern` from `global-skills/verify-implementation/scripts/fix_provenance.py` `scope_rules` from `global-skills/verify-plan/scripts/plan_structure.py` and `path_matches` from `global-skills/implement/scripts/task_gate.py` by path, without changing them; `check_scope` is not called, because it reads the live worktree. The required runtime is Git 2.38 or later, for `merge-tree --write-tree`; the verifier exits 2 with a clear message on older Git. Register `github:verify` in `package.json` and AGENTS.md. Add a "Pull requests and merge evidence" section to `docs/WORKFLOW.md` covering: evidence authoring, `candidate` before merge, the exact `gh pr merge` command, reverifying with `merge` or `history` from a fresh clone, re-review when base or head moves, the bypass record, and the activation-commit bootstrap exception. Link that section from `specification/README.md`. Cite SCRIPT-02, 03, 05, 06 and 07; SCRIPT-01 is met by the standard library only; SCRIPT-04 is N/A.
- **Acceptance criteria:**
  - [ ] In a replayable temporary Git fixture with a bare origin, a merge carrying valid evidence passes `merge` and `history` from a fresh clone after its head branch is deleted.
  - [ ] Each of these fails with exit 1: wrong first or second parent, merge not on first-parent history, merge tree differing from head, base not an ancestor of head, stale `Review:` SHA, a required check `FAIL` or `NOT RUN`, a missing, duplicate or unlisted row, `NOT RUN` without a reason, a governance pin mismatch or `not yet adopted` while the lock exists, an unlisted approver, `approved by` with no `MAINTAINERS` at base, a missing or malformed `pr-evidence.json` at base, `not required` while a code-owned path changed, a single-parent commit with a wrong subject, a `T{n}` commit touching its task's or the plan-wide Must not touch path, an unknown task ID, a merge in `Base..Head` whose second parent is not reachable from `Base`, a merge whose tree differs from the clean `merge-tree` result, and a direct or rewritten commit under `history`.
  - [ ] A clean "Update branch" style merge (second parent reachable from `Base`, tree equal to the clean merge) inside `Base..Head` passes without a subject or scope check. A `T{n}` commit touching a path outside Likely files that is not denied passes with a `WARN scope` line. `Check:` rows whose names contain spaces and `/` parse correctly for `PASS`, `FAIL` and `NOT RUN`.
  - [ ] A repository without `governance.lock.json` at head passes with `not yet adopted`; an optional check `NOT RUN` with a reason passes.
  - [ ] Unknown objects and unreadable files exit 2. No test uses the network.
  - [ ] `test_task_gate.py`, `test_close_plan.py` and `test_fix_provenance.py` pass unchanged.
- **Verification:** `bun run verify`, `bun run plans:check`
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria are met, and `bun run verify` and `bun run plans:check` pass.
- [ ] Every item under _Specification changes_ is ticked and matches delivered behaviour. No unintended paths changed.
- [ ] Before closure, the `specification/HUMAN.md` rehearsal item has the maintainer's evidence rows with every observed result matching the expected one; a mismatch becomes a review fix.
- [ ] No setting is applied to a live repository by an agent.

## Risks and open questions

- **Blocking:** None
- **Non-blocking:** The governance plan names its pin file both `governance.lock.json` and `governance.lock`. T3 reads `governance.lock.json` and its `commit` field; if governance settles on another name, the follow-up belongs to that plan's review. Owner: governance-repository-bootstrap.
- **Non-blocking:** Agent commits are authored with the maintainer's Git identity (currently auto-configured as `alex@Mac.lan`). `.github/MAINTAINERS` must list the exact emails used, and the maintainer should set a stable `user.email`. Owner: maintainer, through the HUMAN.md item.
- **Non-blocking:** No CI/CD request file exists in this repository. The legacy hub request's rebase-and-merge choice conflicts with the preserved-SHA contract and is not adopted here.
- **Non-blocking:** If Team-plan rulesets cannot require workflows, the fallback is weaker against a PR that edits its own caller workflow. The outside-contributor approval gate is the mitigation, and Part C records the residual risk.

## Escalations

None.

## Review fixes

None.
