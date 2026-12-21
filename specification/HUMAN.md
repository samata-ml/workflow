# Human tasks

Record maintainer decisions, approvals and manual observations here as new work begins.

- [ ] PR/CI rehearsal (github-pull-requests-and-ci). Maintainer actions on a disposable organisation repository with a fork; the agent applies no setting.
  1. Confirm `.github/MAINTAINERS`: it already names you as `alexduncan 710774+alexduncan@users.noreply.github.com` (maintainer decision of 2026-12-21). Add every other email your commits use, and set a stable `user.email`.
  2. Apply Part C of `docs/repository-settings-baseline.md`: the `pr-checks` and `code-owners` rulesets and the organisation `workflows` rule. Record whether the organisation accepted the rule (ruleset mode) or you used the fallback caller.
  3. Set `HUB_SCRIPTS_SHA` in `.github/workflows/static-checks.yml` through an ordinary PR once the scripts commit is on the published default branch, then update the organisation ruleset's workflow pin to that PR's merge commit. Record both SHAs here: HUB_SCRIPTS_SHA `<sha>`, ruleset pin `<sha>`.
  4. Open one PR per case: a clean change, template injection, a bidirectional override, a tag character, an unpinned action, an unpinned image, an unsigned outside commit, an exempt maintainer PR, a maintainer PR carrying a non-maintainer commit, a check-surface change without approval, a bypassed maintainer PR and a crashing check.
  5. Record the observed check-run names; any difference from `verify`, `static-checks-unicode`, `static-checks-pins`, `static-checks-zizmor` and `static-checks-dco` (or the `hub / ...` forms) fails the case.
  - Timing: run this rehearsal on the final commit of `plan/github-pull-requests-and-ci`, after review fixes R3 and R4 land and before closure.
  - Evidence, one dated row per case: case, PR URL, expected result, observed result, maintainer login.
  - Standards: cites SCRIPT-01, 02, 05, 06 and 07; SCRIPT-03 is met through `github:test` in `verify`; SCRIPT-04 is N/A.
  - Rows: _none yet_
