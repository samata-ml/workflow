# Delegated phase (finalise-plan)

This section applies only when the prompt names the role `author`, a plan path, a target ref, an expected plan blob and `finalise-plan` as the coordinator. Without all five, ignore it: every standalone invocation keeps steps 1–10 unchanged, including asking the user the blocking questions in step 8 and the `/verify-plan` hand-off in step 9.

- **No onward delegation.** Never start `finalise-plan`, `verify-plan`, `implement` or another lifecycle session. Scout delegation (step 2) is unchanged.
- **Preflight, no edit.** Run `bun run git:sync <target>`, then confirm the plan blob and target still match the expected snapshot. If they differ, or the plan's Blocking field is not `None` at phase start, return a block receipt naming the reason and edit nothing. A delegated author never answers or decides a recorded question.
- **Resolve technical findings** from the latest `changes-requested` history row under the existing ambiguity gate: revise the plan, invalidate prior approval first where step 7 applies, and record the change.
- **Human choices.** If a question genuinely needs the human, never ask in this session. Write the numbered questions into the single `- **Blocking:**` line, each with its options and a recommendation, keep the status `draft`, validate, and land that draft in one commit. Recorded questions are answered only in a standalone `/create-plan <plan-path>` session, whose step 8 asks them, folds in the answers and submits.
- **Otherwise** submit (step 8) once the Blocking field is `None`.
- **One commit.** Confirm the index status, run `bun run plans:check <plan-path>`, commit only your own paths in exactly one commit and land it with `bun run git:land <target>` (step 10); the coordinator's target is `plan/<slug>` in the pull-request lane. Do not start a reviewer.
- **Receipt.** Return the role, your actual session identity, the starting plan blob, the landed commit if any, and any `BLOCKED` or permission result. On any failure return a block receipt rather than retrying around it.
