# History: V1 workflow bundle and container publication handoff

**Plan:** [../v1-workflow-bundle-publication.md](../v1-workflow-bundle-publication.md)

## Implementation and verification log

| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| ---------- | ---- | ------------- | ----------------------------- |
| —          | —    | —             | Not started                   |

## Plan review history

| Reviewed (UTC) | Agent (model) | Decision | Findings |
| -------------- | ------------- | -------- | -------- |

## Change log

| When (UTC)           | Change                   | Reason                                                                                                                                                                 |
| -------------------- | ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2026-12-18T11:32:33Z | Initial draft            | Extract the protected distribution and agent setup portion of the V1 organisation plan; reuse the in-flight Dev Container implementation.                              |
| 2026-12-19T18:13:39Z | Invalidated approval     | Rename the destination to samata-ml/workflow and make workspace-local install a phase-1 prerequisite for web-ml                                                        |
| 2026-12-19T18:13:51Z | Renamed and phased       | Destination `samata-ml/workflow`; the clone-local install becomes a phase-1 prerequisite that keeps new-hub sessions off the global links; implemented in the new hub. |
| 2026-12-19T22:12:49Z | Invalidated approval     | Research review: sign or attest the image and bundle, and add the agent-config trust rule for the clone-local install                                                  |
| 2026-12-19T22:17:17Z | Research review revision | Added signing and attestation, a protected publish environment and the rule that fork-supplied agent configuration is never loaded by the shipped profiles.            |
| 2026-12-19T22:57:34Z | Invalidated approval     | Decouple the Dev Container migration: release the skills bundle first with an image-less lock and add the image in a later release                                     |
| 2026-12-19T22:59:59Z | Dev Container decoupled  | The skills bundle releases first with an image-less lock. The image release follows the migration handoff, built in this repository.                                   |
