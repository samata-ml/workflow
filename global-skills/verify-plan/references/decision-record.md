# Verification decision format

## Approved

- Plan path, reviewer (actual agent + model), UTC time.
- Evidence inspected (via `codebase-scout` + spec checks): key specs, files, interfaces, tests, and `AGENTS.md` commands checked.
- Decisions/assumptions checked: concise findings.
- No BLOCKER or MAJOR issues; any surviving MINOR or SUGGESTION findings with owners.
- Recorded metadata: `Status: ready`, `Verification: approved`, Verified by/date and Verified hash.
- Next step: assign one eligible Tn task to an implementation agent (`/implement`).

## Changes requested

- Plan path and reviewer identity.
- Each blocker/major: severity, concrete plan section, actual repository evidence, why implementer cannot reliably proceed, precise correction needed.
- Any smaller findings separate.
- Record in review history; return/keep `Status: draft`. Do not rewrite architecture directly.
- Next step: planning agent revises plan, resolves open questions, and resubmits (`draft` -> `ready-for-review`).
