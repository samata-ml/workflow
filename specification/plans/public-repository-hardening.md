# Public repository hardening baseline and audit

**Status:** stub | **Updated:** 2026-12-19T22:17:56Z
**Authors:** Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-19T22:17:56Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

**Current behaviour:** The V1 cut lists repository settings as manual maintainer steps. No plan defines one baseline for every repository or checks it, so settings can drift between repositories and a cut cannot prove them.

**Target behaviour:** From `samata-ml/workflow`, a reviewed settings baseline for every public repository and organisation, and a read-only `gh api` audit command that reports each item as `PASS`, `FAIL` or `NOT RUN`. The audit runs at every cut and on a schedule. The checklist itself ships first in the V1 cut instructions.

**Why:** A cut or a drift can be proved from evidence, and the settings that hold the rest of the security design in place are not left to memory.

## Scope

**In scope (when expanded to `draft`)**

- The baseline: secret scanning with push protection, private vulnerability reporting, dependency alerts and updates with a release cooldown, Actions approval for all outside contributors, a read-only default token, no Actions-created or approved PRs, no self-hosted runners, the outside-contributor PR cap, branch and tag rulesets with code-owner review, and the Team organisation rulesets.
- The audit command, its fixtures with synthetic API responses, and its token and output rules.
- Per-repository expectations for governance and conformance, which add signed commits and restricted pull requests.

**Out of scope**

- Applying the settings, which stays a maintainer action.
- Settings-as-code tooling and OpenSSF Scorecard tracking, which are backlog items.
- Repository-side agents.

## Risks and open questions

- **Blocking:** Expand in `samata-ml/workflow` after its root cut. Decide which read scope the audit token needs, and require that an agent session reading public issue text never holds it.
- **Non-blocking:** None
