# Untrusted issue content handling

**Status:** stub | **Updated:** 2026-12-19T22:17:56Z
**Authors:** Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-19T22:17:56Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

**Current behaviour:** No hub code reads GitHub issue text, and the skills treat files as trusted. After the cut, agents and commands will read issues, comments, Discussions and PR text written by strangers.

**Target behaviour:** A shared sanitiser and parser, a deterministic readiness check for issue forms, and token and MCP rules for sessions that read public text. Authority is checked before text is read, so outside text is data and never an instruction.

**Why:** A crafted public issue cannot steer an agent that holds credentials, and a pasted code fence cannot break plan parsing.

## Scope

**In scope (when expanded to `draft`)**

- A library that strips HTML comments, fenced code and hidden Unicode (format and control characters, bidirectional overrides, tag characters, variation selectors) before reading sections, and that checks author association before it accepts plan text, reviews or approvals.
- A readiness workflow that checks required form sections deterministically, with no model in the loop.
- Token scoping (a read-only token for one public repository), lockdown mode for any GitHub MCP server, and fixtures of hostile issues.
- Consumers: [work-item-commands.md](work-item-commands.md) and [issue-hosted-plans.md](issue-hosted-plans.md).

**Out of scope**

- Repository-side AI triage, which V1 excludes.
- The issue forms themselves, which [community-health-templates.md](archive/community-health-templates.md) owns.

## Risks and open questions

- **Blocking:** Expand in `samata-ml/workflow` after its root cut and after [v1-github-intake-and-adoption.md](archive/v1-github-intake-and-adoption.md) is verified ready there.
- **Non-blocking:** None
