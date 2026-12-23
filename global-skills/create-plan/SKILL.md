---
name: create-plan
description: Create or revise implementation-ready technical plans for repository changes, features, refactors, and bug fixes under specification/plans/. Delegates codebase exploration to codebase-scout, enforces an ambiguity gate before ready-for-review, and reads target Verification Commands from the repository AGENTS.md.
model: opus
effort: high
---

# Create Plan

> **Routing Profile:** `Claude Opus 5.5` (High) · `Gemini 4 Argon` (High) · `GPT-6.1 Sol` (High). Delegate raw codebase searches to `codebase-scout` (`Haiku 5.5` / `Gemini 4 Hydrogen`).

Turn a requested change or `stub` into a durable, implementation-ready contract under `specification/plans/` that a cheaper coding agent can execute with minimal architectural reasoning.

**Required outcome:** submit the plan as `ready-for-review`. When a request conflicts with the repository’s vision or boundary, record a declined decision with its reason. Leave a plan at `stub` or `draft` only when the user has been asked the blocking questions in this session and could not answer them. Report exactly which questions remain.

## Boundaries

- `specification/plans/BACKLOG.md` lists deferred obligations. A planning session can promote an item with `bun run plans:records backlog-promote --key <key> --plan <plan-path>` after the indexed plan explicitly takes responsibility. Keep actionable maintainer decisions in the project's `HUMAN.md`.

- **Planning only:** inspect and write plans, `specification/plans/README.md`, and `specification/HUMAN.md` (when repository rules use it). Handle requests only as authorised by the repository boundary and the workflows below. Never modify product source code (`src/`, `css/`, `tests/`).
- **Repository boundary:** Obey the `## Repository boundary` section of root `AGENTS.md`. In a consumer repository, never plan computation the boundary assigns upstream: write one upstream request instead (see step 3a) and plan only the consumer's integration, marking it blocked on the request. In a library repository, phrase every requirement as a general capability; consumer-specific vocabulary, defaults or UI assumptions are a blocking question.
- **Mandatory `codebase-scout` delegation:** Do **not** run direct `Read`, `Grep`, or `Glob` sweeps across the implementation source tree (`src/`, `test/`, `tests/`) from the primary planning session. Always spawn `codebase-scout` first to gather exact file paths, line numbers, exported TypeScript types, Lit element signatures, Web Worker contracts, and Zig/WASM exports. Beyond step 1, the primary planner reads only `./specification/` overview/index documents and targeted specification files. It may `Read` up to three files at known paths.
- **Template fidelity:** Use [assets/plan-template.md](assets/plan-template.md). Preserve its headings, metadata lines, and task fields. Its log, review history and change log live in `history/<slug>.md` ([assets/plan-history-template.md](assets/plan-history-template.md)); write both files and stage both.
- **Ambiguity gate:** If any architectural, UX, accessibility, or API question remains unresolved, document it under `## Risks and open questions` (`- **Blocking:** ...`) and keep the plan status as `draft`. Only transition to `ready-for-review` when **zero** blocking questions remain.
- **Verification parameterization:** Take all build, typecheck, test, lint and plan-gate commands from root `AGENTS.md` (`Verification Commands` / `Commands` section). Never hardcode project-specific commands when `AGENTS.md` specifies them.

## Workflow

1. **Orient.** Use root `AGENTS.md` (`Verification Commands`, `Specification Paths` / `Upstream Library Specs`, domain skills); it is usually in context already, so open it only if it is not, and open `CLAUDE.md` or `GEMINI.md` only if it is a regular file with its own rules. Read `specification/README.md` (plus `specification/VISION.md` / `specification/ARCHITECTURE.md` where governing). Identify the selected plan or stub from `specification/plans/README.md`. Read another plan only when its scope overlaps, and archived plans only when named. When the boundary adopts the pending inbox, follow [Pending request intake](#pending-request-intake) for a standalone named request or unnamed pickup. Otherwise, act on a named request or look for an open request when no plan is named. Select only direct request bodies in `specification/requests/` with an `open` Status field and a valid dated basename. Skip README, decision receipts, archived bodies and files still in the pending inbox. Expand an eligible request into a plan, or decline it with a reason if it conflicts with the vision or boundary. Use the decision and staging rules in step 10.
   Evaluate [the core decision checklist](references/decision-checklist.md) and `specification/decision-checklist.md` if present; answer each item or mark it `N/A — {reason}`.
2. **Scout the codebase.** Spawn `codebase-scout` with targeted questions covering:
   - Affected implementation files, line numbers, and exported interfaces.
   - For downstream plans touching model configuration, worker training or evaluation metrics, upstream contracts through the scout's public boundary: canonical `../web-ml/specification/public-api/model-specifications/` JSON first, then public TypeScript declarations and prose, with installed public equivalents only where present. Cite asset provenance/version; declarations and Markdown are authoritative over projections. A conflict or insufficient public evidence is a blocking question: do not submit until resolved.
   - Existing test files covering the changed surface.
3. **Define outcome & resolve decisions.** State current vs. target behaviour, explicit in-scope/out-of-scope boundaries, constraints (types, WCAG 2.2 AA accessibility, COOP/COEP / `SharedArrayBuffer`, privacy, performance), and technical decisions. If the repository's `AGENTS.md` specifies domain planning skills (e.g., `lit-architecture-planner`, `modern-web-guidance`, `zig-wasm-memory-audit`), apply them now.
   3a. **Upstream requests.** When the boundary assigns work upstream, prepare one complete UTF-8 Markdown request in `open` status from [the upstream request template](assets/upstream-request.md). Describe the general library capability. Use `YYYY-MM-DD-<slug>.md` with a real date and lowercase kebab-case slug. Check the receiver’s tracked `specification/requests/README.md`. When it has the exact `<!-- request-intake-format: 2 -->` marker, insert `<!-- request-body-format: 2 -->` as the first nonblank line after the title and label each requested outcome `- **Q1:**`, `- **Q2:**`, and so on. With an adopted pending inbox, validate the registered absolute primary checkout and publish there using the create-only procedure below. Otherwise follow the existing submission rule and create the request at its final path. Report the final upstream request path `specification/requests/<basename>`. In the consumer plan’s `## Risks and open questions`, add a non-blocking dependency on that path for legacy requests, or on the eventual permanent receipt at `specification/requests/receipts/<basename>` for v2. The one request file is the only upstream write.
4. **Distil required reading & specification changes.** List minimal exact paths/sections in `## Required reading` for the implementer, and list every `specification/` document/status/gap that will change under `## Specification changes`.
5. **Decompose into bounded tasks.** Author ordered tasks (`T1`, `T2`, …) with `Depends on`, `Risk` (`routine` or `needs care`), `Likely files`, `Must not touch`, `Implementation`, testable `Acceptance criteria`, and `Verification` commands taken strictly from `AGENTS.md` `Verification Commands`. Use [Proportionate testing](references/decision-checklist.md#proportionate-testing) to specify coverage for changed behaviour and include negative and edge cases where applicable.
   - **Path-only scope fields:** `Likely files` and `Must not touch` (and any optional plan-wide `**Must not touch:**` line under `## Scope`) must contain **only** `None` or comma-separated backticked repository-relative filesystem paths or globs (for example `` `src/a.ts`, `docs/`, `tests/*.test.ts` ``), optionally followed by `—` and explanatory prose. A trailing `/` matches a directory prefix; entries containing `*`, `?` or `[` use `fnmatch.fnmatchcase` on the full POSIX path (`*` crosses `/`). Never use absolute paths, `..` components, tildes, variables or shell syntax.
   - **Where non-path invariants belong:** State API, symbol and behavioural invariants under `Constraints and invariants`, `Implementation` or `Acceptance criteria` — never inside `Likely files` or `Must not touch`.
   - **Ambiguous existing plans:** `bun run plans:task <plan> --check-scope --task <ID>` refuses ambiguous free text; run it only for an eligible unfinished T task of a `ready` plan. If an approved plan has ambiguous path fields, invalidate prior approval (step 7), revise them to this grammar and re-submit for review. For draft or submitted plans, inspect the fields against this grammar and use `bun run plans:check`.
6. **Write the plan.** Use lower-case kebab-case (`specification/plans/<slug>.md`). Record your **actual** agent product and model (`Agent (Model)`) and UTC timestamp (`date -u '+%Y-%m-%dT%H:%M:%SZ'` or `AGENTS.md` timestamp command). Keep status `draft` while authoring or if any blocking question remains.
7. **Invalidate prior approval before revising a verified plan.** Before editing normative sections of a `ready` or `ready-for-review` plan, run:
   ```sh
   bun run plans:review invalidate specification/plans/<name>.md --reason '<why revision is needed>'
   ```
   Record the reason in `## Change log`. Never silently alter a verified plan without invalidating its hash.
8. **Resolve blockers, then submit (Ambiguity Gate).**
   - If blocking questions remain under `## Risks and open questions`, ask the user them now, all at once, each with your recommended answer and the alternatives (use the harness's question tool where available). Fold the answers into the plan, record them as decisions, and re-check. Repeat until none remain. Do not stop at `draft` merely because a question exists.
   - If the user cannot answer, keep `**Status:** draft`, update `specification/plans/README.md`, commit under step 10 and report the remaining questions verbatim. An imported request may be marked `planned` with a link to that draft because the plan exists.
   - When **zero** blocking questions remain (`- **Blocking:** None`), submit the plan to `ready-for-review`:
     ```sh
     bun run plans:review submit specification/plans/<name>.md --agent '<Agent>' --model '<actual model>'
     ```
9. **Validate and hand off.** For a new plan with no index row, include `--description '<one-line description>'` on `submit`. Transitions update the index row. Run `bun run plans:check specification/plans/<name>.md` as configured in `AGENTS.md`. Hand off to `/verify-plan` in a fresh session (a new conversation or forked context, never the authoring one; the same agent product and model are allowed). If the harness can start a new independent session (for example Claude desktop's start-session tool), offer to start `/verify-plan specification/plans/<name>.md` there; otherwise end the report with that exact command. End the session with the [reporting contract](../implement/references/reporting.md) sections: remaining blocking questions as question blocks under Needs your decision, the `/verify-plan` invocation under Next.
10. **Commit and land.** For an intake decision use the rules below. For other plan work, the pull-request lane (`.github/pr-evidence.json` on `main`) targets `plan/<slug>` (created by `git:sync plan/<slug> --create`), never `main`; the private lane targets `main` until that branch exists. Run `bun run git:sync <target>` before editing. Commit the plan, its history sidecar, the index and any `specification/HUMAN.md` change as `{slug} plan: {summary}`, staging explicit paths only. Use `bun run git:land <target>` and stop on `BLOCKED:`, unless its output ends with `REMEDY: agent:`, which you follow once ([§ Wrapper remedies](../implement/references/reporting.md#wrapper-remedies)). For sync, explicit-path `git add`, `git commit` and land, follow root `AGENTS.md` § Git workflow for `GIT WRITE DENIED:`, snapshots, scoped approval and one verified replay.

Record every normative editor in Authors; plan review runs in a fresh session, never the authoring conversation (same agent product and model allowed; the actual reviewer identity is recorded). Checkbox and progress state is fingerprint-neutral. Normative changes use the specification workflow and review; a maintainer may separately record an authorised wording correction through the maintainer-only amendment procedure in `docs/WORKFLOW.md`. Agents do not invoke that command.

## Pending request intake

Read [references/pending-intake.md](references/pending-intake.md) when the boundary has adopted the pending inbox and you handle a standalone named request or unnamed pickup. It holds the create-only inbox steps, the `Decision session` ref rules and the land checks. A named ordinary plan operation and a delegated author keep their usual entry points.

## Delegated phase (finalise-plan)

Read [references/delegated-phase.md](references/delegated-phase.md) only when the prompt names the role `author`, a plan path, a target ref, an expected plan blob and `finalise-plan` as the coordinator. Every standalone invocation keeps steps 1–10 unchanged.

## Status transitions

- `stub`: initial scope note; expanded into `draft` by `/create-plan`.
- `draft`: newly authored, has open blocking questions, or returned from `/verify-plan` with changes requested.
- `ready-for-review`: zero blocking questions remain; submitted for adversarial `/verify-plan` audit.
- `ready`: independently verified and fingerprinted by `/verify-plan`.
- `implemented`: executed and verified by `/implement`; awaiting `/verify-implementation`.
- `archived`: audited and closed by `/verify-implementation`.

## Quality standard

Optimise for **decision completeness**, not length. Be explicit where a cheaper implementer might guess wrong; terse where repository patterns are unambiguous. Use British English for prose.

## Permissions

Commands it may request under the target `AGENTS.md` and project policy include `plans:records request-decide`, `plans:records backlog-promote`, `plans:check`, `plans:review submit` or `invalidate`, the repository timestamp, and `plans:task <plan> --check-scope --task <ID>` only for an eligible pending task. The write boundary covers the plan, index, repository-authorised human decision record and request or receipt paths authorised for the session’s role above. This skill's frontmatter grants no tools; project settings and higher-priority rules decide access, and no grant widens this phase's authority.
