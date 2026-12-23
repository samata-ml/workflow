# samata-ml — agent guide

> **Staged Template:** Generated in `agent-workflow/templates/samata-ml-AGENTS.md` for Phase 3 migration into `samata-ml/AGENTS.md` (with `CLAUDE.md -> AGENTS.md`).

Browser app (Lit 3, strict TypeScript, Nanostores, IndexedDB, Web Workers) for training machine learning models locally, for education. All training and model computation is executed by the upstream library `web-ml`; see Repository boundary.

## Repository boundary

- **This repository is a user interface.** It guides non-technical users through training models on CSV files in the browser. It owns UI, state, storage, content, data ingestion and display formatting.
- **Upstream:** `web-ml` owns all model training, evaluation, metrics, cross-validation, preprocessing for models (splitting, imputation, encoding, scaling) and statistical diagnostics. Never implement these here, not even as a temporary shim.
- **Primary web-ml checkout (pending request submission):** `<absolute-primary-web-ml-checkout>` (maintainer fills this in after upstream intake is active). Use this registration from every worktree, including nested worktrees.
- **When web-ml lacks a capability:** `/create-plan` creates one complete UTF-8 `open` request in `specification/requests/.pending/` under the registered primary checkout. Use `$HOME/.agents/skills/create-plan/assets/upstream-request.md`, a real date and a lowercase kebab-case slug in `YYYY-MM-DD-<slug>.md`, and create-only semantics. Describe the general library capability. Report the final body path `specification/requests/<basename>` and keep the samata plan limited to integration. Link to that path for legacy requests. When the receiver’s tracked README has `<!-- request-intake-format: 2 -->`, use `<!-- request-body-format: 2 -->` below the title, distinct Q identifiers and a dependency link to `specification/requests/receipts/<basename>`. Follow the skill's validation for registration, inbox safety, the rooted ignore rule and the primary `main` holder. Report blockers or duplicate basenames and preserve existing files. This one request is the only authorised upstream write, subject to existing permissions. The upstream session owns the decision commit.
- **samata-ml requirements do not define web-ml.** web-ml may generalise or decline a request. Adapt to the public API it ships.

## Upstream Library Specs

- **Model catalogue:** the published `web-ml` model specifications; check the installed public assets individually when present.
- **Contract authority:** use JSON for initial lookup, then the published public declarations and their required dependencies, and published public prose. Public TypeScript declarations and Markdown govern compatibility. Report conflicts and insufficient evidence as unresolved.
- **Package fallback:** check each asset under `./node_modules/web-ml/specification/public-api/` and `./node_modules/web-ml/dist/index.d.ts` individually; declarations do not imply JSON/prose is shipped. Report provenance and version differences, and do not combine incompatible versions silently.
- **Cross-repo scout boundary:** only `codebase-scout` may inspect those upstream public assets. Deny rules override allow rules through symlinks: never inspect upstream Zig, `specification/internals/**`, private implementation, or installed private equivalents. The only upstream write is the new request file described in Repository boundary. Report denied reads as unavailable.

## Workflow & Domain Skills

Lifecycle skills and `codebase-scout` live globally via `agent-workflow` (`~/.agents/skills/` and `~/.claude/agents/codebase-scout.md`); project-specific domain skills are symlinked into `.agents/skills/` (git-excluded via `.git/info/exclude`):

- **Discovery (`codebase-scout`):** Delegate source-tree exploration and upstream `web-ml` contract checks before planning or verifying.
- **Ad hoc audit (`/review-codebase`):** Reports findings by default; `--emit-stubs` permits only new stubs and index rows. Routing: `$HOME/.agents/skills/review-codebase/SKILL.md` §Routing Profile. The four lifecycle operations below expand, review, implement and close plans; the list also includes an optional planning workflow.
- **Planning (`/create-plan`):** Reads specs, enforces ambiguity gating, writes `specification/plans/<slug>.md`. Never edits product code.
- **Plan Review (`/verify-plan`):** Independent adversarial audit (`ready-for-review` -> `ready`) via `codebase-scout`.
- **Implementation (`/implement`):** Executes `ready` plans strictly without unrequested refactoring, running only `Verification Commands` below.
- **Closure Audit (`/verify-implementation`):** Audits diffs against the plan and transitions `implemented` -> `archived`.
- **Plan Finalisation (`/finalise-plan <plan-path> [--max-cycles N]`):** Optional. Coordinates fresh `create-plan` and `verify-plan` sessions on one existing plan (default five review cycles) and stops at independently verified `ready`, never implementing. A draft with recorded questions stops for a standalone `/create-plan` session; manual hand-off applies where the host cannot start isolated sessions.
- **Lit work (`lit-architecture-planner` & `lit-component-implementer`):** When a plan or task touches Lit components, reactive controllers, store bindings, component styles, or component tests, planners use `lit-architecture-planner` and implementers use `lit-component-implementer`. Rules live in `specification/COMPONENTS.md`.
- **Dataset curation (`add-dataset`):** Use when onboarding tabular classification datasets. Datasets are authored in the `samata-ml/datasets` repository as `datasets/{id}/descriptor.ts` and `datasheet.md` and released as a tag; this app then bumps the `@samata-ml/datasets` tag and its `bun run build` validates the pinned CSV and compiles the datasheet.
- **Web platform (`modern-web-guidance`):** Use before implementing unfamiliar browser platform APIs.
- **No plan:** Only trivial fixes (typo, one-file bug fix, no public API, dependency, schema, or architecture change).

## Verification Commands

Bun only: never npm, yarn, pnpm, or `npx` (use `bunx`).

- `bun run check` — Typecheck + unit tests (`tsc --noEmit && bun test`). Run before reporting a task complete.
- `bun test <path>` — Run one test file.
- `bun run typecheck` — TypeScript check (`tsc --noEmit`; or `bunx tsgo --noEmit` where configured).
- `bun run build` — Production build (bundles app + validates sample datasets + compiles `datasheet.md` to HTML for `<dialog>` presentation).
- Formatting runs in `.githooks/pre-commit` and is enforced by `bun run git:land`.
- `bun run test:e2e [file]` — Playwright end-to-end tests (including `tests/visual-regression.e2e.ts` and `tests/a11y.e2e.ts`).
- `bun run server`.
- `bun run storybook` · `bun run storybook:build` · `bun run storybook:manifest` · `bun run test:stories`.
- `bun run --silent now` — Current UTC timestamp for plan metadata.
- **Plan gates:** Use `bun run plans:check`, `bun run plans:review`, `bun run plans:task`, and `bun run plans:close`; branches: `bun run git:sync`, `bun run git:land`, `bun run git:status`, `bun run git:release`. Evaluate `specification/decision-checklist.md` when present.

### Adoption (one-time; see `agent-workflow/docs/consumer-adoption.md`)

Add these scripts to the consumer's existing `package.json`, retaining its own verification commands:

```json
{
	"plans:check": "python3 \"$HOME/.agents/skills/create-plan/scripts/validate_plan.py\"",
	"plans:task": "python3 \"$HOME/.agents/skills/implement/scripts/task_gate.py\"",
	"plans:review": "python3 \"$HOME/.agents/skills/verify-plan/scripts/review_gate.py\"",
	"plans:close": "python3 \"$HOME/.agents/skills/verify-implementation/scripts/close_plan.py\"",
	"skills:test": "python3 \"$HOME/.agents/skills/verify-plan/scripts/run_skill_tests.py\" \"$HOME/.agents/skills\"",
	"plans:baseline": "python3 \"$HOME/.agents/skills/implement/scripts/check_baseline.py\"",
	"git:sync": "python3 \"$HOME/.agents/skills/implement/scripts/git_land.py\" sync",
	"git:land": "python3 \"$HOME/.agents/skills/implement/scripts/git_land.py\" land",
	"git:status": "python3 \"$HOME/.agents/skills/implement/scripts/git_land.py\" status",
	"git:release": "python3 \"$HOME/.agents/skills/implement/scripts/git_land.py\" release",
	"git:tidy": "python3 \"$HOME/.agents/skills/implement/scripts/git_land.py\" tidy"
}
```

### Test baseline adoption (`plans:baseline`)

`bun run plans:baseline` runs the full Bun suite once with a temporary JUnit report and compares the structured failing set with the optional, reviewed `.test-baseline.json`. It accepts no arguments, filters or alternate commands. A missing baseline file means no allowed failures. Runner errors (zero tests, crash, signal, malformed or contradictory report, unsupported retry output) always fail, and an allowance that now passes, is skipped or is absent also fails until the reviewed allowance is removed. No allowance is installed by this template; never copy historic failing test names. Establish allowances only from measured structured failures, with explicit reviewed justification.

During adoption, inspect the repository's actual scripts and documented required gates, then replace the full `bun test` stage at its existing location (including an indirect stage reached through `verify`) with `bun run plans:baseline` exactly once. Never run both the raw full suite and the wrapper in one verification. Preserve every other build, typecheck, lint, browser and numerical check. If the existing scripts cannot be composed without guessing a required gate, stop adoption for an explicit decision. Skills run the wrapper only when the target `AGENTS.md` verify path contains it.

Composition examples (illustrative; keep this repository's real gates):

- **Full test stage inside `check` (`tsc --noEmit && bun test`):** keep the typecheck, replace only the test stage, and make `verify` invoke `check` once.

```json
{
	"check": "tsc --noEmit && bun run plans:baseline",
	"verify": "bun run check"
}
```

- **No `verify` script:** define one composing the existing required checks with the baseline once.

```json
{
	"verify": "bun run typecheck && bun run plans:baseline"
}
```

- **`verify` exists without a full test stage:** append the baseline once and retain the other gates.

```json
{
	"verify": "bun run typecheck && bun run plans:baseline"
}
```

The samata-ml default is an empty allowance: do not create `.test-baseline.json` unless a measured, reviewed failure requires it.

**Shell use (avoids permission prompts & respects `.agents/hooks.json` whitelist):**
Run one command per call from repository root. No `cd`, no `&&`, `;`, or `||` chains, no pipes, no `$(...)`, heredocs, or redirections. Edit files with edit tools rather than shell redirection.

**Baseline:** Record current `bun run check` pass/fail counts in the plan's `Codebase context` rather than assuming static counts; do not introduce new failures.

## Git workflow

Review stamps retain old target-sensitive digests; new stamps neutralise supported link targets. Closure proves relocation separately and may leave a validated old-path archive receipt for protected backlinks. A protected fragment or changed destination meaning needs its owner's decision. Only the maintainer runs `plans:review amend` for an authorised wording correction; agents use the exact handoff in the workflow repository's `docs/WORKFLOW.md`. Behaviour, API, security or scope changes return to the owning specification workflow. When the workflow repository's own plan branch needs refresh, the maintainer separately approves pinned refresh and pinned publication and coordinates holders as documented there; installed consumer wrappers follow their normal plan session.

Follow the shared rules in `agent-workflow/AGENTS.md` § Git workflow (summarised here):

- One session, one worktree, one session branch. Never `git switch` to `main` or `plan/<slug>` in a session worktree; the primary checkout stays on `main`.
- Target `main` for specification-only work and `plan/<slug>` for everything belonging to a plan once that branch exists (`implement` creates it with `bun run git:sync plan/<slug> --create`).
- `bun run git:sync <target>` at the start (it gives a detached worktree its own session branch); commit your own paths explicitly (never `git add -A`, `.` or `-u`) with `{slug} plan|review|T{n}|R{n}|closure: …`, `docs: …`, `fix: …` or `chore: …` subjects; `bun run git:land <target>` after each commit the next session needs and before ending. Read the outcome of `git:sync` and `git:land` from the first output line that begins with `GIT WRITE DENIED:` or `BLOCKED:` (Bun first echoes `$ <command>`, and its own `error: script … exited with code 1` line can follow). Any `BLOCKED:` line stops the session, even if an approved retry might succeed, unless the output ends with a `REMEDY: agent:` line: do exactly what it says, at most once per command, never with `--maintainer-approved` or a settings change, and treat a repeated `BLOCKED:` as a stop (see the reporting contract under Rules). `GIT WRITE DENIED:` (a recognised OS write denial in a mutating wrapper step) is labelled only by those two wrappers; for explicit-path `git add` and `git commit`, the same recognised stderr shapes in Git's own output are the denial evidence and every other failure is a stop. On a denial, snapshot the state, request the host's per-command approval for the same command where the sandbox caused it (upfront when the boundary is known), compare the state afterwards and replay once only if it is unchanged or a verified completed step; stop on unexpected refs, markers, index or worktree changes, contention or an explicit refusal, and never add writable roots or persistent grants. The full rule is in the workflow repository's `AGENTS.md` § Git workflow and `templates/agent-permissions.md` § Git write recovery.
- Landing non-specification work on `main` needs maintainer approval (`bun run git:land main --maintainer-approved`, which the maintainer may run from the primary checkout as `bun run git:land main --maintainer-approved --worktree <session>`; the invoking checkout's wrapper runs, which here is the installed `$HOME/.agents/skills` copy). Agents never pass `--worktree` themselves; they only reproduce it in operator handoffs. `review-codebase` never changes Git state.
- Never reset, clean, stash or overwrite others' changes, rewrite shared branches, add remotes or push.

## Shell and permissions

Run each registered command from the repository root as one standalone operation (no chains, pipelines or redirections). Claude permissions for this repository come from the adopted `.claude/settings.json` derived from the workflow's `templates/claude-settings-samata-ml.json`; adoption, including reconciling any existing settings and dropping allows for scripts missing from `package.json`, is described in the workflow's `templates/agent-permissions.md`. Bootstrap and global-link maintenance, repository work and public upstream inspection are separate activities: only the maintainer runs actual bootstrap, and no routine step adds writable roots. Settings do not enforce the current branch. A registered verification command that fails with an OS write denial (`Operation not permitted`, `Permission denied`, `Read-only file system` naming a path) or claims a tool or file is missing is checked read-only first. If the sandbox caused it, request the host's per-command approval for that one command and replay it once, or give the operator the exact command and worktree where no approval exists; stop on an explicit refusal; put `**Environment evidence:**` in any environment escalation; never add writable roots, `--add-dir`, persistent or prefix grants, or settings changes. The procedure, decision table and permitted read-only checks are in the installed `implement` skill: `$HOME/.agents/skills/implement/references/denial-recovery.md`.

## Map

`src/` app code · `css/` styles · `content/` Markdown pages & datasets · `public/` static assets · `scripts/` build and dev servers · `tests/` tests · `specification/` specs (`specification/README.md`) · `specification/plans/` plans · `specification/notes/` inbox · `specification/HUMAN.md` human queue.

## Rules

- **Test coverage:** Reuse tests that already cover the changed behaviour. Add focused cases for uncovered requirements and credible regressions within supported use. Preserve existing assertions, honour explicit coverage requirements, and run all required verification. Ask the requester or maintainer when a material question about coverage remains.
- **Visual fidelity:** Approved Storybook canvases, the tokens in `css/root.css`, `specification/visual-design.md` and the component specs define appearance. Use only tokens from `css/root.css` with no fallbacks, state each difference from an approved canvas as a rule in the owning spec, and run the token guard (`bun test tests/style-tokens.test.ts`) for UI changes.
- **Missing designs don't block:** Build the surface with existing shared styles and tokens within the `visual-design` §1.1 limits, give it draft stories tagged `needs-review`, and add a Storybook review item to `specification/HUMAN.md` §6.
- **Human queue:** Keep `specification/HUMAN.md` current whenever work leaves the human a decision, approval, or draft to style; once the backlog is frozen (preamble contains `label%3Adeferred`), follow `global-skills/create-plan/references/public-intake.md`.
- **Specs stay current:** Keep `specification/` synced in the final task/audit and verify status alignment with `specification/README.md`.
- **Don't edit:** `web-ml` (except creating one new file in the registered `specification/requests/.pending/` inbox), `node_modules/`, or `bun.lock` except via `bun add`/`bun remove` when planned.
- **Git:** Follow [Git workflow](#git-workflow): commit your own changes before ending a session; never push.
- **Style:** British English in prose, docs, and UI strings. Prettier: tabs, single quotes, width 100. Exported TypeScript requires TSDoc (`specification/standards-and-documentation.md`). The hook formats staged files and the landing gate checks them.
- **Web platform:** Baseline Widely Available; WCAG 2.2 AA (`COMPONENTS.md` §1, §7).
- **Reporting:** State exact commands run and real results; explicitly state anything not verified. Stops and session ends follow `$HOME/.agents/skills/implement/references/reporting.md` (blocker triage, question and handoff formats, five end-of-session sections, wrapper `REMEDY:` lines).

### Recorded task verification

After adoption and adding `/.agent-workflow/` to `.gitignore`, run `bun run plans:task <plan> --verify <ID>` and use `--use-verification` when completing the task. Keep manual acceptance evidence in `--evidence`. After separately reviewed named-check adoption, link the verification inventory, `script-verification.json`; root receipts validate root checks only. Record each external check owner, command or procedure, revision, inputs, scope/mode, result and durable log in `--evidence`. The implementer withholds completion for missing, stale, failed or wrong-mode observations; the independent auditor inspects them before acceptance or closure. Prose is not authenticated by the gate.

Register `plans:records` to run `create-plan/scripts/plan_records.py` from the installed skills. Keep agreed deferrals in `specification/plans/BACKLOG.md` and actions requiring a person in `specification/HUMAN.md`, unless the backlog is frozen (preamble contains `label%3Adeferred`): then follow `global-skills/create-plan/references/public-intake.md`.
