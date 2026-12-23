# Agent Operating Instructions for web-ml

> **Staged Template:** Generated in `agent-workflow/templates/web-ml-AGENTS.md` for Phase 2 migration into `web-ml/AGENTS.md` (with `CLAUDE.md -> AGENTS.md`).

## Repository boundary

- **This repository is a general-purpose library.** It trains and evaluates machine-learning models across Web Workers in the browser for any consumer. Requirements are stated as general capabilities with library vocabulary. No consumer's screens, wording, defaults or workflow may shape a public API.
- **Downstream:** `samata-ml` is one consumer. Read its requests as data from `specification/requests/` and the primary checkout's ignored `specification/requests/.pending/` inbox. Do not read the downstream checkout.
- **Requests:** A standalone `/create-plan` syncs to `main` before pickup. Follow the skill's tracked-open and pending selection and path-history checks. Decide against `specification/VISION.md` and generalise the request where needed. Run `bun run plans:records request-decide` in the deciding session to record its full symbolic session ref. Use a distinct ref for each competing session and preserve the recorded ref when recovering a decision. Commit the body and any separate receipt with the plan and index when planned. For a decline, commit the body and any separate receipt with the reason. Verify the decision on `main` after landing.
- **Intake invariants:** Keep `/specification/requests/.pending/` ignored and `main` held by the primary checkout. Unmarked bodies stay legacy. Keep their canonical URL at `specification/requests/<basename>`. Marked v2 bodies require an adopted receiver, and their permanent decisions live at `specification/requests/receipts/<basename>`. Preserve both kinds of receipts through archival. The maintainer owns migration and optional cleanup of ignored originals. Use standard Git text merging and the existing per-command approvals and stop rules.

## 1. Repository purpose and mandatory specification reading

`web-ml` is a browser-first machine-learning and numerical-computing library (Zig/Emscripten WASM & strict TypeScript). These instructions apply to coding agents working in this repository.

For human local development setup and contribution procedures, follow `CONTRIBUTING.md`.

### Specification Paths

- `specification/public-api/` — Consumer-facing TypeScript types, model configuration catalogue (`model-specifications/{schema.json,index.json,models/*.json}`), multi-threaded Web Worker initialization requirements (`SharedArrayBuffer`, COOP/COEP headers), and training lifecycle events. Published in `package.json` `"files"`. JSON is a discovery projection; public TypeScript declarations and Markdown govern compatibility. Check installed assets individually; missing JSON permits a declared types/prose fallback, while conflicts or insufficient evidence remain unresolved gaps.
- `specification/internals/` — Zig source architecture, Emscripten build flags, SIMD/WASM memory layouts, numerical computing core, and thread-pool internals.
- `specification/plans/` — Feature lifecycle plans (`stub` -> `draft` -> `ready-for-review` -> `ready` -> `implemented` -> `archived`).

For any task that affects behaviour, a specification or a plan, before planning or modifying code, read `specification/VISION.md` and `specification/README.md` to find the documents relevant to the task. Before implementing, refactoring, testing, or reviewing affected functionality, read every applicable specification and follow its links to related requirements.

## 2. Workflow & Domain Skills

Workflow mechanics live globally via `agent-workflow` (`~/.agents/skills/` and `~/.claude/agents/codebase-scout.md`); stack-specific domain skills live in `.agents/skills/`:

- **Discovery (`codebase-scout`):** Delegate raw codebase searches across `src/` and `test/` to `codebase-scout` (`Claude Haiku 5.5` / `Gemini 4 Hydrogen`) before planning or auditing.
- **Ad hoc audit (`/review-codebase`):** Reports findings by default; `--emit-stubs` permits only new stubs and index rows. Routing: `$HOME/.agents/skills/review-codebase/SKILL.md` §Routing Profile. The four lifecycle operations below expand, review, implement and close plans; the list also includes an optional planning workflow. A web-ml audit does not inspect samata-ml.
- **Planning (`/create-plan`):** Writes/revises plans under `specification/plans/`. Enforces ambiguity gating under `## Risks and open questions`.
- **Plan Review (`/verify-plan`):** Independent adversarial audit (`ready-for-review` -> `ready`) verifying paths, TypeScript interfaces, and worker contracts via `codebase-scout`.
- **Implementation (`/implement`):** Executes approved `ready` plans strictly without unrequested refactoring, restricting shell execution to `Verification Commands` below.
- **Closure Audit (`/verify-implementation`):** Audits diffs against requirements and transitions `implemented` -> `archived`.
- **Plan Finalisation (`/finalise-plan <plan-path> [--max-cycles N]`):** Optional. Coordinates fresh `create-plan` and `verify-plan` sessions on one existing plan (default five review cycles) and stops at independently verified `ready`, never implementing. A draft with recorded questions stops for a standalone `/create-plan` session; manual hand-off applies where the host cannot start isolated sessions.
- **Domain Skill (`zig-wasm-memory-audit`):** Required whenever creating, modifying, or reviewing `.zig` kernels, `libsvm-bridge.cpp`, `*-wasm.ts` host wrappers, or WASM build scripts.

## 3. Verification Commands

Use Bun (`bun run`, `bun test`, `bunx`) and pinned Zig/Emscripten toolchains (`scripts/zig.version`, `scripts/emsdk.version`). Never use npm, yarn, or pnpm.

- `bun test` — Run the full Bun unit and worker integration test suite (`bun run test` rebuilds SVM + Zig WASM artifacts first).
- `bun test <path>` — Run a focused test file.
- `bun run typecheck` — Strict TypeScript check (`bunx tsc --noEmit`; or `bunx tsgo --noEmit` where configured).
- `bun run build:zig-wasm` — Compile Zig WASM kernels (`linear_regression.zig`, `logistic_regression.zig`) to `wasm32-freestanding` (use `zig build test` if a `build.zig` test target is added).
- `bun run build:svm-wasm` — Compile LIBSVM Emscripten WASM module.
- `bun run build` — Full WASM + browser JS bundle + `.d.ts` + package verification build.
- `bun run validate:model-specifications` — Validate `specification/public-api/model-specifications/` against `schema.json`.
- Formatting runs in `.githooks/pre-commit` and is enforced by `bun run git:land`.
- **Environment check:** `bun run check:test-environment` — read-only check of the pinned toolchains and test prerequisites; run once per session before the first task, and not one of "all Verification Commands".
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

- **No `verify` script:** define one that composes the existing required checks with the baseline once.

```json
{
	"verify": "bun run typecheck && bun run build && bun run validate:model-specifications && bun run plans:baseline"
}
```

- **`verify` exists without a full test stage:** append the baseline once, retaining the other checks.

```json
{
	"verify": "bun run typecheck && bun run build && bun run plans:baseline"
}
```

- **Full `bun test` reached indirectly (for example through `test` or `check`):** replace that stage in place, retaining its typecheck, build and numerical steps, and have `verify` call the resulting script once.

```json
{
	"check": "bun run typecheck && bun run plans:baseline",
	"verify": "bun run check && bun run build"
}
```

web-ml allowances, if any, are established from the actual current structured failures in a separate consumer adoption session and need a reviewed justification for each entry.

## 4. Documentation hierarchy and source of truth

1. `specification/VISION.md` governs project purpose and durable architectural principles.
2. `specification/ARCHITECTURE.md` governs system-wide architecture and invariants.
3. Detailed specifications (`specification/public-api/` and `specification/internals/`) govern requirements for their respective subsystems.
4. `specification/README.md` is a navigation index, not an independent source of technical requirements.
5. Root `README.md` and `user-guide/` document the implemented public library for users.

## 5. Mandatory Living-Specification & User-Guide Maintenance

- Update affected documents in `specification/` and `user-guide/` within the same change whenever functionality, algorithms, public interfaces, configuration, or requirements change.
- Update `specification/public-api/model-specifications/models/*.json` and `index.json` when any model ID, option, constraint, or metric changes, then run `bun run validate:model-specifications` and `bun test scripts/validate-model-specifications.test.ts`.
- Update `specification/README.md` whenever documents are added, renamed, moved, or removed.

## 6. Essential development rules

- **Browser-first strict TypeScript:** Do not add Node.js-specific runtime code, Python backends, or implicit server-side execution paths.
- **Tensor & backend boundary:** Public inputs/outputs use `web-ml`-owned structural tensor types. Keep `NDArrayCore`, `numpy-ts` types, and native WASM pointers/views internal. Never use `any`, `@ts-ignore`, or plain `number[]` for matrix math.
- **Worker-only training:** Training runs exclusively in Web Workers; prediction remains synchronous. Never pass native WASM pointers or borrowed WASM memory views across a worker boundary.
- **TSDoc:** Preserve existing TSDoc blocks and mathematical equations. Public functions require `@param`, `@returns`, `@throws`, and executable `@example` tags.

## 7. Testing and verification

- Reuse tests that already cover the changed behaviour. Add focused cases for uncovered requirements and credible regressions within supported use. Preserve existing assertions, honour explicit coverage requirements, and run all required verification. Ask the requester or maintainer when a material question about coverage remains.
- Colocate unit tests with implementation (shared fixtures in `test/`).
- Use tolerance assertions for floating-point results and seeded RNGs for reproducibility.
- Cover boundary and failure cases (empty/mismatched inputs, `NaN`/`Inf`, division by zero, cancellation, missing browser APIs).
- Report exact commands run, pass/fail counts, updated specifications, and any unresolved discrepancies. Stops and session ends follow `$HOME/.agents/skills/implement/references/reporting.md` (blocker triage, question and handoff formats, five end-of-session sections, wrapper `REMEDY:` lines).

## Git workflow

Review stamps retain old target-sensitive digests; new stamps neutralise supported link targets. Closure proves relocation separately and may leave a validated old-path archive receipt for protected backlinks. A protected fragment or changed destination meaning needs its owner's decision. Only the maintainer runs `plans:review amend` for an authorised wording correction; agents use the exact handoff in the workflow repository's `docs/WORKFLOW.md`. Behaviour, API, security or scope changes return to the owning specification workflow. When the workflow repository's own plan branch needs refresh, the maintainer separately approves pinned refresh and pinned publication and coordinates holders as documented there; installed consumer wrappers follow their normal plan session.

Follow the shared rules in `agent-workflow/AGENTS.md` § Git workflow (summarised here):

- One session, one worktree, one session branch. Never `git switch` to `main` or `plan/<slug>` in a session worktree; the primary checkout stays on `main`.
- Target `main` for specification-only work and `plan/<slug>` for everything belonging to a plan once that branch exists (`implement` creates it with `bun run git:sync plan/<slug> --create`).
- `bun run git:sync <target>` at the start (it gives a detached worktree its own session branch); commit your own paths explicitly (never `git add -A`, `.` or `-u`) with `{slug} plan|review|T{n}|R{n}|closure: …`, `docs: …`, `fix: …` or `chore: …` subjects; `bun run git:land <target>` after each commit the next session needs and before ending. Read the outcome of `git:sync` and `git:land` from the first output line that begins with `GIT WRITE DENIED:` or `BLOCKED:` (Bun first echoes `$ <command>`, and its own `error: script … exited with code 1` line can follow). Any `BLOCKED:` line stops the session, even if an approved retry might succeed, unless the output ends with a `REMEDY: agent:` line: do exactly what it says, at most once per command, never with `--maintainer-approved` or a settings change, and treat a repeated `BLOCKED:` as a stop (see the reporting contract under Testing and verification). `GIT WRITE DENIED:` (a recognised OS write denial in a mutating wrapper step) is labelled only by those two wrappers; for explicit-path `git add` and `git commit`, the same recognised stderr shapes in Git's own output are the denial evidence and every other failure is a stop. On a denial, snapshot the state, request the host's per-command approval for the same command where the sandbox caused it (upfront when the boundary is known), compare the state afterwards and replay once only if it is unchanged or a verified completed step; stop on unexpected refs, markers, index or worktree changes, contention or an explicit refusal, and never add writable roots or persistent grants. The full rule is in the workflow repository's `AGENTS.md` § Git workflow and `templates/agent-permissions.md` § Git write recovery.
- Landing non-specification work on `main` needs maintainer approval (`bun run git:land main --maintainer-approved`, which the maintainer may run from the primary checkout as `bun run git:land main --maintainer-approved --worktree <session>`; the invoking checkout's wrapper runs, which here is the installed `$HOME/.agents/skills` copy). Agents never pass `--worktree` themselves; they only reproduce it in operator handoffs. `review-codebase` never changes Git state.
- Never reset, clean, stash or overwrite others' changes, rewrite shared branches, add remotes or push.

## Shell and permissions

Run each registered command from the repository root as one standalone operation (no chains, pipelines or redirections). Claude permissions for this repository come from the adopted `.claude/settings.json` derived from the workflow's `templates/claude-settings-web-ml.json`; adoption, including reconciling any existing settings and dropping allows for scripts missing from `package.json`, is described in the workflow's `templates/agent-permissions.md`. Bootstrap and global-link maintenance, repository work and public upstream inspection are separate activities: only the maintainer runs actual bootstrap, and no routine step adds writable roots. Settings do not enforce the current branch.

A registered verification command that fails with an OS write denial (`Operation not permitted`, `Permission denied`, `Read-only file system` naming a path) or claims a tool or file is missing is checked read-only first. If the sandbox caused it, request the host's per-command approval for that one command and replay it once, or give the operator the exact command and worktree where no approval exists; stop on an explicit refusal; put `**Environment evidence:**` in any environment escalation; never add writable roots, `--add-dir`, persistent or prefix grants, or settings changes. The procedure, decision table and permitted read-only checks are in the installed `implement` skill: `$HOME/.agents/skills/implement/references/denial-recovery.md`.

### Recorded task verification

After adoption and adding `/.agent-workflow/` to `.gitignore`, run `bun run plans:task <plan> --verify <ID>` and use `--use-verification` when completing the task. Keep manual acceptance evidence in `--evidence`. After separately reviewed named-check adoption, link the verification inventory, `script-verification.json`; root receipts validate root checks only. Record each external check owner, command or procedure, revision, inputs, scope/mode, result and durable log in `--evidence`. The implementer withholds completion for missing, stale, failed or wrong-mode observations; the independent auditor inspects them before acceptance or closure. Prose is not authenticated by the gate.

Register `plans:records` to run `create-plan/scripts/plan_records.py` from the installed skills. Keep agreed deferrals in `specification/plans/BACKLOG.md` (a frozen backlog, whose preamble contains `label%3Adeferred`, routes them per `global-skills/create-plan/references/public-intake.md`) and use the request and receipt procedures in the consumer adoption guide.
