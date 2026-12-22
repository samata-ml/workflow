# History: Pull-request-only main for the lifecycle tooling

**Plan:** [../pull-request-only-main.md](../pull-request-only-main.md)

## Implementation and verification log

| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| ---------- | ---- | ------------- | ----------------------------- |
| —          | —    | —             | Not started                   |

## Plan review history

| Reviewed (UTC) | Agent (model) | Decision | Findings |
| -------------- | ------------- | -------- | -------- |

## Change log

| When (UTC)           | Change                         | Reason                                                                                                                                                                                                                                                                                                                                                                               |
| -------------------- | ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 2026-12-22T13:09:41Z | Initial draft                  | Maintainer request of 2026-12-22 after PR #4 (merge 768d5b7) and PR #5 (merge 33417e7). Maintainer decisions of 2026-12-22: maintainer pushes and opens PRs, closure before the PR, lane declared by `.github/pr-evidence.json` on `main`, `git:land main` always refused in that lane.                                                                                              |
| 2026-12-22T13:38:13Z | Invalidated approval           | Maintainer revised the git:land main decision: the REMEDY: operator: line must also give the post-merge update of local main (git -C <primary> pull --ff-only origin main).                                                                                                                                                                                                          |
| 2026-12-22T13:38:46Z | Revised `git:land main` remedy | Maintainer revision of 2026-12-22: still always BLOCKED with or without `--maintainer-approved`. The `REMEDY: operator:` line now ends with `git -C <qprimary> pull --ff-only origin main`, because `git:sync main` rebases onto local `main`. The plan adds the `<qprimary>` placeholder and aligns the sync `NOTE:`, the handoff, the WORKFLOW job and the risk with that command. |
