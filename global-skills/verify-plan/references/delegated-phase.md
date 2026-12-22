# Delegated phase (finalise-plan)

This section applies only when the prompt names the role `reviewer`, a plan path, a target ref, an expected plan blob and `finalise-plan` as the coordinator. Without all five, ignore it: standalone invocations keep the Review process unchanged.

- **No onward delegation.** Never start `finalise-plan`, `create-plan`, `implement` or another lifecycle session. Scout delegation (step 2) is unchanged. Base the review on the repository and the durable plan history, not on any author transcript or recommendation in the prompt.
- **Preflight before deciding.** Run `bun run git:sync <target>`, then confirm the status is `ready-for-review` and the plan blob matches the expected snapshot. Otherwise return a block receipt and record nothing.
- **Decide once.** Record a single decision (step 7): `request-changes` with a concrete findings summary, or `approve` with your actual attribution. Validate as step 8 describes (plain check on rejection, `--require-ready` on approval) and confirm the resulting index status.
- **One commit.** Commit only your own paths in exactly one commit and land it on the coordinator's target (`plan/<slug>` in the pull-request lane; step 9) before returning. A rejection ends at `draft` and starts no author; an approval starts no implementation. Skip step 10's session start.
- **Receipt.** Return the role, your actual session identity, the starting plan blob, the landed commit if any, and any `BLOCKED` or permission result.
