# Repository settings baseline

Every `samata-ml` repository passes this baseline, in three parts. Applying a setting is a maintainer action. The routes below use settings pages or read-only `gh api` calls. GitHub's endpoints and policy names change, so confirm each route against GitHub's current documentation before relying on it, and record `NOT RUN` for any item whose route you cannot run. A read-only audit command from the [repository hardening plan](../specification/plans/public-repository-hardening.md) replaces these manual routes once it exists.

Set `repo=samata-ml/<repository>` and `org=samata-ml` before running the routes.

## Part A: before the root push

Apply and verify each item in the empty repository. Part A gates the root push.

| Item                                          | Verification route                                                                                                                                               |
| --------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Secret scanning with push protection          | `gh api "repos/$repo" --jq '.security_and_analysis'` shows `secret_scanning` and `secret_scanning_push_protection` as `enabled`.                                 |
| Private vulnerability reporting               | `gh api "repos/$repo/private-vulnerability-reporting" --jq .enabled` prints `true`.                                                                              |
| Dependency alerts                             | `gh api -i "repos/$repo/vulnerability-alerts"` returns `204`.                                                                                                    |
| Actions approval for all outside contributors | `gh api "repos/$repo/actions/permissions/fork-pr-contributor-approval" --jq .approval_policy` prints `all_external_contributors`.                                |
| Read-only default workflow token              | `gh api "repos/$repo/actions/permissions/workflow" --jq .default_workflow_permissions` prints `read`.                                                            |
| No Actions-created or approved pull requests  | `gh api "repos/$repo/actions/permissions/workflow" --jq .can_approve_pull_request_reviews` prints `false`.                                                       |
| No self-hosted runners                        | `gh api "repos/$repo/actions/runners" --jq .total_count` prints `0`, and `gh api "orgs/$org/actions/runner-groups"` lists no group that includes the repository. |
| Outside-contributor pull request cap          | Repository settings, under the contributor and interaction limits. Record the observed setting; the plan that adds the audit command confirms an API route.      |

## Part B: straight after the root push

Apply before any other change reaches the default branch. Part B gates every change after the root.

| Item                                                                    | Verification route                                                                                                                                             |
| ----------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Default-branch ruleset that requires a pull request                     | `gh api "repos/$repo/rulesets"` lists an active branch ruleset on the default branch, and `gh api "repos/$repo/rulesets/<id>"` includes a `pull_request` rule. |
| Default-branch ruleset that blocks force-push and deletion              | The same ruleset includes `non_fast_forward` and `deletion` rules.                                                                                             |
| Tag ruleset that blocks update, force-push and deletion of release tags | `gh api "repos/$repo/rulesets"` lists an active tag ruleset, and its detail includes `deletion`, `non_fast_forward` and `update` rules.                        |

## Part C: before the repository merges an outside contribution

Part C gates the first merge of any outside contribution. In `samata-ml/workflow` it also gates the `web-ml` root push, and it follows the pull requests that deliver the files below. Later repositories reuse the organisation settings.

| Item                                                                             | Verification route                                                                                                                                                   |
| -------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Code-owner review in the repository rulesets                                     | The ruleset's `pull_request` rule has `require_code_owner_review` set to `true`, and the repository has a `CODEOWNERS` file.                                         |
| Organisation ruleset that requires the hub's static workflow, with its DCO check | `gh api "orgs/$org/rulesets"` lists an active ruleset with a `workflows` rule for the hub's static workflow, pinned by full commit SHA, that targets the repository. |
| `samata-ml/.github` defaults                                                     | `gh api repos/samata-ml/.github --jq .private` prints `false`, and the repository holds `SECURITY.md`, `CODE_OF_CONDUCT.md` and the profile README.                  |

The static workflow, DCO check, code owners and defaults are built in `samata-ml/workflow` after its root, so part C there waits for the pull requests that deliver them.
