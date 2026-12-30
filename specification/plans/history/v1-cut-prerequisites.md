# History: Hub prerequisites for the V1 sibling cuts

**Plan:** [../v1-cut-prerequisites.md](../v1-cut-prerequisites.md)

## Implementation and verification log

| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| ---------- | ---- | ------------- | ----------------------------- |
| —          | —    | —             | Not started                   |

## Plan review history

| Reviewed (UTC) | Agent (model) | Decision | Findings |
| -------------- | ------------- | -------- | -------- |

## Change log

| When (UTC)           | Change                                                                                                                                                                                                                                                                                                                                                                                                                          | Reason                                                                                                                                    |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| 2026-12-29T23:51:28Z | Initial draft from T1 to T3 of v1-sibling-cuts at `d4ae843`, with the installer trust rule, a stub installer the hook really calls, a 600-second limit for `bun install`, corrected publication statements, the rule that a hold completes nothing, and the second workflow release in the maintainer queue.                                                                                                                    | Maintainer decisions of 2026-12-29, answering the v1-sibling-cuts review: the hub changes must reach `main` before the first sibling cut. |
| 2026-12-30T00:21:02Z | Invalidated approval                                                                                                                                                                                                                                                                                                                                                                                                            | Align cut table rows 1.1 and 2.1 with v1-sibling-cuts at afc6a5b                                                                          |
| 2026-12-30T00:21:18Z | Cut table aligned with v1-sibling-cuts at `afc6a5b`: row 1.1 names the second release with its own approval and the rollback between the two releases, and states the precondition that this plan merges to `main` before the V1 sibling cuts branch is refreshed; row 2.1 takes the merged adoption PRs, the workflow one an ordinary PR outside V1 sibling cuts. The cut table risk now names `afc6a5b` as the owning source. | v1-sibling-cuts revised at `afc6a5b` after its review (maintainer request of 2026-12-30).                                                 |
