# samata-ml onboarding

Perform these steps in a dedicated samata-ml session:

1. Run `git status --porcelain`. If it lists anything, stop and ask the maintainer to commit those changes on `main` first (specification-only changes as `docs: …`, others on their own branch); never stash, reset or commit them yourself. Work in this session's own worktree and session branch, synced with `main`; do not switch branches in the primary checkout.
2. Add the `package.json` scripts in `templates/samata-ml-AGENTS.md`, retaining repository-specific verification scripts, including `plans:baseline`. Adopt the staged-file hook and landing gate using the formatting runbook.
3. Add `.gitattributes` with `* text=auto eol=lf`.
4. Copy `templates/samata-ml-decision-checklist.md` to `specification/decision-checklist.md`.
5. Run `bun run plans:review migrate <plan> --agent '<Agent>' --model '<Model>'` on each active v1 plan. A legacy hash mismatch returns a plan to `draft` for independent review.
6. Run `bun run plans:close archive <plan>` for each legacy `implemented` plan.
7. Once `bun run skills:test` passes through global links, use `git rm -r` on the in-repository lifecycle skill copies.
8. Inspect the actual `package.json` scripts and documented required gates. Replace the full `bun test` stage at its existing location (including one reached indirectly through `verify`) with `bun run plans:baseline` exactly once, following the composition examples in `templates/samata-ml-AGENTS.md`; if `verify` is absent, define it from the existing required checks plus the baseline once. Stop for an explicit decision if a required gate cannot be composed without guessing.
9. Leave `.test-baseline.json` absent (empty allowance); no allowances are copied from this workflow.
10. Run the repository's `bun run verify` and confirm the baseline ran exactly once, with no raw full `bun test` alongside it, and that it was a full, non-bail run: the repository's Bun test configuration must not stop at the first failure or restrict which tests run.
11. Copy `templates/samata-ml-AGENTS.md` to `AGENTS.md` and align any command hook or whitelist with `agent-workflow/docs/consumer-adoption.md` § Permissions. Keep the `## Repository boundary` section. Follow § Pending upstream requests, confirm upstream intake and migration checks, and verify the registered absolute primary `web-ml` checkout from a nested worktree. Keep the existing submission rule until the shared skill and both boundary rules are active. Enable v2 body markers, Q identifiers and permanent receipt links after confirming the receiver’s tracked v2 marker. Leave `.claude/settings.json` to step 14.
12. Add `.claude/worktrees/` and `.worktrees/` to `.gitignore`.
13. Commit the adoption on your session branch with explicit paths as `chore: adopt agent workflow`, then ask the maintainer to approve landing it (`bun run git:land main --maintainer-approved`).
14. Permissions (separate adoption session, maintainer approval): follow `templates/agent-permissions.md` to review `templates/claude-settings-samata-ml.json`. Inspect the actual `package.json` scripts and drop allows for scripts that are absent, reconcile the existing `permissions` and `sandbox` settings (never merge into broad existing allows), and keep the template uninstalled until the fresh-session checks pass. Do not modify global settings, hooks or Antigravity grants in this session.
