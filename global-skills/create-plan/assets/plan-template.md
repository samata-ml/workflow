# <Concise plan title>

**Status:** draft | **Updated:** YYYY-MM-DDTHH:MM:SSZ
**Authors:** <Actual agent> (<Actual model>) | **Created:** YYYY-MM-DDTHH:MM:SSZ
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

**History:** [history/<slug>.md](history/<slug>.md)

## Goal

**Current behaviour:** <What the code currently does, supported by scout-verified paths.>

**Target behaviour:** <What users or integrations should observe when complete.>

**Why:** <Purpose and expected benefit.>

## Scope

**In scope**

- <Explicit change>

**Out of scope**

- <Explicit non-goal>

**Constraints and invariants**

- <Important unchanged behaviour, compatibility, accessibility, privacy or security constraint>

## Required reading

Optional section: delete if not needed. The implementer reads only these, plus each task's likely files.

- `<path>` §<section> / lines <n–m> — <why it is needed>

## Codebase context

Facts verified by `codebase-scout`, so downstream agents need not re-sweep the tree.

- **Relevant specifications:** `<path>` — <relevance>
- **Relevant implementation:** `<path>` — <current responsibility>
- **Tests and commands:** `<path>` / `<command from AGENTS.md Verification Commands>` — <what they validate; baseline result>
- **Web guidance:** None / `<guide-id>` — <decision taken from it>
- **Visual reference:** None / `<approved reference>` — as the repository's visual-design specification names it / `draft — needs review`; deviations: <rules or none>
- **Domain skills:** None / `<skill-name>` for `<task IDs>`
- **Assumptions requiring verification:** None / <clearly identified assumption>

## Technical decisions

| Decision | Chosen approach and rationale            | Rejected alternative / trade-off |
| -------- | ---------------------------------------- | -------------------------------- |
| <Choice> | <Exact contract or mechanism and reason> | <Alternative and why not>        |

### Interfaces and behaviour

<Specify data shapes, state transitions, API boundaries, edge-case rules and a11y semantics where they matter. For opt-in compact briefs, follow the task brief requirements convention in docs/WORKFLOW.md. Remove this instruction when filling the template.>

## Specification changes

Optional section: delete if not needed. State what `specification/` must say once this plan is implemented.

- [ ] `<Spec path>` §<Section> — <Present-tense rule the spec will state>; status <Old> → <New>
- [ ] None — <Why no spec describes this behaviour; use this line alone>

## Implementation tasks

### T1 — <Bounded outcome>

- **Depends on:** None
- **Risk:** routine / needs care — <why>
- **Likely files:** `<exact/path>`, `<directory/>`, `<glob/*.ts>` — <optional note>
- **Must not touch:** `<exact/path or glob>` — <why>
- **Implementation:** <Concrete change. Include constraints and invariants. Put API, symbol and behavioural invariants here or in Acceptance criteria, never in the path fields above (they accept only `None` or backticked repository-relative paths/globs, optionally followed by `—` prose).>
- **Acceptance criteria:**
  - [ ] <Observable positive behaviour>
  - [ ] <Failure or edge-case behaviour, where applicable>
- **Verification:** `<command from AGENTS.md Verification Commands>` / <specific manual check>

For opted-in verification use `checks: ID, ID` instead, immediately followed by `- **Required full checks:** ID, ID` or `- **Required full checks:** None`. Run `bun run plans:task <plan> --preflight-verification` during authoring.

- **Progress:** [ ] Not started

### T2 — <Next bounded outcome>

- **Depends on:** T1
- **Risk:** routine
- **Likely files:** `<exact/path>`
- **Must not touch:** None — <optional note>
- **Implementation:** <Concrete change>
- **Acceptance criteria:**
  - [ ] <Observable behaviour>
- **Verification:** `<command from AGENTS.md Verification Commands>` / <specific manual check>
- **Progress:** [ ] Not started

## Verification and definition of done

- [ ] All task acceptance criteria met.
- [ ] Relevant verification commands from `AGENTS.md` pass with no new failures.
- [ ] Type-check, lint, and build checks pass; the staged-file hook and landing gate enforce formatting.
- [ ] Accessibility (WCAG 2.2 AA), privacy/security, and contract-compatibility checks completed where applicable.
- [ ] Every item under _Specification changes_ is ticked, and specifications match the implemented code.
- [ ] No unintended changes outside the tasks' likely files.

## Risks and open questions

- **Blocking:** None / <Question requiring a decision before ready-for-review>
- **Non-blocking:** None / <Risk, mitigation and owner>

## Escalations

None.

## Review fixes

None.
