---
name: review-codebase
description: Audit a selected repository scope for evidence-backed maintenance findings and optionally emit minimal nonduplicate plan stubs.
model: opus
effort: high
context: fork
---

# Review codebase

> **Routing Profile:** Claude Opus 5.5 (High) · Gemini 4 Carbon (High) · GPT-6.1 Sol (High).

Audit the active repository against its specification. By default report only; do not fix code, update existing plans, change Git state, or create a branch or commit. If asked to do those things, explain the boundary and hand off to the appropriate lifecycle skill. Only new `specification/plans/{slug}.md` files and new rows in its existing index may be written, and only when authorised below.

## Scope and discovery

Use `specification/plans/BACKLOG.md` as deferred-work evidence. Exclude it from the plan inventory.

Parse `$ARGUMENTS` as an optional target path, subsystem name or specification file and optional standalone `--emit-stubs` in any position; repeated flags are equivalent to one. Report unsupported flags and ask for clarification before discovery or writes. With no target audit the active repository against its specification overview/index; do not infer an earlier audit. Resolve paths within the active repository. Only `codebase-scout` may cross into the upstream public allowlist when the active repository is `samata-ml`.

Use root `AGENTS.md`; it is usually in context already, so open it only if it is not, and open `CLAUDE.md` or `GEMINI.md` only if it is a regular file with its own rules. Read the specification overview if present; report absence and use the available specification index and [rubric](references/audit-rubric.md), without creating files. Read `$HOME/.agents/skills/create-plan/references/decision-checklist.md` and `specification/decision-checklist.md` if present. Report each missing checklist, apply the embedded core questions in the rubric, and mark unavailable domain checks `not assessed — checklist absent`; this does not prevent findings or authorised stubs.

Delegate enumeration, exact signatures, tests and the existing-plan inventory to read-only `codebase-scout`. Preserve its 600-word response cap; request further targeted responses when needed. Use the rubric. Cite a verified file/section or symbol for each conclusion; missing evidence is an assessment gap, not a confirmed defect.

Return a table `Finding ID | Theme | Severity | Evidence | Proposed Stub Slug | Existing Plan`, then short impact and correction notes. Use IDs F1, F2, etc.; severity is `blocker`, `major`, or `minor` based on impact, not plan approval. Group related findings into one proposal. Check semantic overlap and filename collisions against every index row, direct active plan file and archived plan name, including unindexed files. Take archived plan names from index rows and the `bun run plans:check` listing, and read an archived plan by explicit path only when its row or filename overlaps a finding. Link existing matches. Consolidate same-batch slug collisions; never invent numbered duplicates.

Validate any archive receipt using `bun run plans:check` and inspect its canonical archive and index row. Count a valid receipt and its archive as one plan for semantic overlap, while reserving both physical paths for collisions. Report malformed or dangling receipts and reserve their paths without following them. Keep unindexed real plans visible as findings or overlap candidates even when validation reports the missing row.

## Emission

`--emit-stubs` authorises all evidenced, nonduplicate proposals within scope without another confirmation. A later maintainer instruction naming finding IDs may authorise only those findings. Neither authorises editing source, existing plans, existing index rows or Git state, even if the request also asks for those changes.

Before writing, recheck both direct and archived path collisions, including receipts, and read the latest index. Repeat both pathname checks immediately before exclusive creation. If `specification/plans/README.md` is absent or lacks the five-column table `| Plan | Status | Authors | Reviewer | Description |`, report only and identify the required repair. Use the plan validator configured in root `AGENTS.md`. Never run whole-repository formatting.

Use one actual UTC batch timestamp (`date -u '+%Y-%m-%dT%H:%M:%SZ'`), the emitting agent's actual identity and model, and lower-case kebab-case slugs. Exclusively create each file; skip and report a write-time collision without overwriting. Preserve pre-existing rows and surrounding sections. For each newly created stub write the following five metadata lines after the title, then the specified sections, substituting actual values for all brace tokens:

```markdown
# {concise finding theme}

**Status:** stub | **Updated:** {now}
**Authors:** {agent} ({model}) | **Created:** {now}
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

**Current behaviour:** {verified defect and exact evidence paths}

**Target behaviour:** {observable intended outcome}

**Why:** {impact}

## Scope

**In scope**

- {bounded affected surfaces}

**Out of scope**

- {adjacent work excluded}

## Risks and open questions

- **Blocking:** {unresolved decisions or None}
- **Non-blocking:** {risks/assessment gaps or None}
```

Append exactly one row per emitted stub to the existing five-column table, preserving all prior rows:

```text
| [{slug}.md]({slug}.md) | stub | {agent} ({model}) | — | {one-line theme and finding IDs} |
```

Escape literal cell pipes as `\|` and collapse cell newlines to spaces. Do not add tasks or approval stamps; `/create-plan` expands stubs later.

Run from the active repository root once per emitted stub:

```sh
bun run plans:check specification/plans/{slug}.md
```

A nonzero result is failure. Remove only this invocation's new files and appended rows, preserving concurrent and unrelated edits. If safe removal is impossible because of concurrent changes, stop and report exact remaining paths without overwriting. Report every created path and its validator result. End the session with the [reporting contract](../implement/references/reporting.md) sections: the findings table under Done, authorised stubs under Next.

## Permissions

Commands it may request: `plans:check` and the repository timestamp. Write boundary: report-only by default; authorised emission creates only new stubs and index rows, with no Git mutations. This skill's frontmatter grants no tools; project settings and higher-priority rules decide access, and no grant widens this phase's authority.
