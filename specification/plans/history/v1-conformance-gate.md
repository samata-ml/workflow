# History: Maintainer-owned conformance repository and release gate

**Plan:** [../v1-conformance-gate.md](../v1-conformance-gate.md)

## Implementation and verification log

| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| ---------- | ---- | ------------- | ----------------------------- |
| —          | —    | —             | Not started                   |

## Plan review history

| Reviewed (UTC) | Agent (model) | Decision | Findings |
| -------------- | ------------- | -------- | -------- |

## Change log

| When (UTC)           | Change                   | Reason                                                                                                                                            |
| -------------------- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2026-12-18T11:32:33Z | Initial draft            | Record the maintainer's V1 requirement for conformance tests outside coding-agent write access and enforceable CI/CD evidence.                    |
| 2026-12-19T18:13:46Z | Invalidated approval     | Conformance moves to phase 2 and gates the app cut and later web-ml releases, not the first web-ml cut                                            |
| 2026-12-19T18:13:51Z | Moved to phase 2         | Maintainer decision of 2026-12-19: the first `web-ml` cut does not wait for conformance; the gate covers the app cut and later `web-ml` releases. |
| 2026-12-19T22:12:50Z | Invalidated approval     | Research review: add the static conformance stage, principle-ID binding, check-surface protection and Team-plan rulesets                          |
| 2026-12-19T22:17:17Z | Research review revision | Added the static stage, principle-ID traceability, repository restrictions on conformance itself and the Team organisation ruleset.               |
