# Implementation handoff prompt

Run `/implement specification/plans/<plan-slug>.md` in a new session.

The skill does the rest: it checks the approval stamp, runs every open `Rn` and `Tn` item in order with its gates, commits and lands each item on `plan/<plan-slug>`, marks the plan `implemented`, and starts `/verify-implementation` in a fresh context. It stops early only on a blocker, and records the blocker in `## Escalations`.

To run a single task instead, name it: `/implement specification/plans/<plan-slug>.md T3`.

Agents without skill support should follow `$HOME/.agents/skills/implement/SKILL.md` directly. Use only the target repository's `AGENTS.md` Verification Commands, and complete tasks with `bun run plans:task <plan> --complete <ID> …`; never hand-edit progress or log rows.
