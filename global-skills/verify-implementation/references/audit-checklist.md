# Implementation Audit Checklist

Verify every item against `git diff`, test command output, and the target repository's `AGENTS.md` before transitioning `implemented` -> `archived`.

- [ ] **Automated Gate Compliance:** `bun run plans:review check`, `bun run plans:task --check-complete`, and `bun run plans:check` pass with the plan path and options configured in root `AGENTS.md`.
- [ ] **Verification Commands Pass:** Every applicable routine command under `AGENTS.md` `Verification Commands` (excluding any `**Environment check:**` entry, which runs once before them, and maintainer/CI/baseline-only commands) passes with zero new failures. The staged-file hook and landing gate enforce formatting.
- [ ] **Line-by-Line Spec & Diff Audit:**
  - Every item in `## Scope` (In scope) and each task's `Acceptance criteria` is visibly satisfied in the diff.
  - Zero edits to `Must not touch` files or unrequested refactors outside plan scope.
  - No `any`, `@ts-ignore`, or type-suppression workarounds introduced.
- [ ] **Domain & Cross-Repo Invariants:**
  - For `web-ml`: WASM memory bounds/alignment (`zig-wasm-memory-audit`), worker-only training, TSDoc completeness, `specification/public-api/` & `model-specifications/` sync.
  - For `samata-ml`: `COMPONENTS.md` rules, CSS token discipline (only `css/root.css`, no fallbacks), WCAG 2.2 AA & i18n keys (no literal UI strings), upstream `web-ml` contract alignment.
- [ ] **Living Specifications Synced:** All items under `## Specification changes` are applied and ticked, and `specification/README.md` matches actual spec status lines.
- [ ] **Approval and links:** Trace each normative destination from the approved revision through amendments and the verified preimage to the closure diff. For each projected section link, verify the canonical tracked ready/implemented source, neutral v2 approval and HEAD/index preimage, the path-only edit, unchanged fragment and heading, and the exact target move in the same commit. When auditing a citing plan later, inspect that closure commit and its parent; a neutral digest alone does not prove destination equivalence. Confirm the original reviewer, time and digest survive; validate any whole-document old-path receipt and report ineligible fragments or unexplained changes in meaning for an owner decision.
- [ ] **Amendment evidence:** Match every amendment row and dedicated commit to its actual before/after diff, maintainer, reason and old/new verified hashes, including amendments before branch creation. Report orphan rows and unaccounted changes.
- [ ] **Clean Closure:** `Status` transitions `implemented` -> `archived` and `specification/plans/README.md` is updated.
