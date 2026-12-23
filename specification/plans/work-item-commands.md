# Deterministic work-item commands

**Status:** stub | **Updated:** 2026-12-19T22:17:56Z
**Authors:** Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-19T17:51:38Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

**Current behaviour:** `plans:records` in `global-skills/create-plan/scripts/plan_records.py` can add, promote and list backlog items, but cannot close one. Agents edit `specification/HUMAN.md` by hand. No script calls `gh` or the GitHub API, so after the cut agents would create, find and close issues through ad hoc commands. Reading and rewriting whole Markdown lists costs agents tokens and invites format errors that reviews then catch.

**Target behaviour:** Short, deterministic commands record work items with one-line output. In `samata-ml/workflow` and the repositories that adopt it, `gh`-backed `work:add`, `work:list` and `work:close` handle `deferred` and `maintainer-action` issues using the label and `Key:` conventions of [v1-github-intake-and-adoption.md](archive/v1-github-intake-and-adoption.md). Adding is idempotent by stable key.

**Why:** Agents spend fewer tokens on work records, and records stay well formed without review churn.

## Scope

**In scope (when expanded to `draft`)**

- `work:add --kind deferred|maintainer-action --key --summary [--source …]`, `work:list --kind` and `work:close`. Each prints a compact line or URL, searches by `Key:` before posting, and reuses an existing issue on retry.
- A default that never publishes public content without maintainer approval, such as a local outbox or draft that the maintainer publishes.
- A documented procedure for network, proxy and `gh` authentication failures, since the verification denial rules exclude network denials.
- Skill and AGENTS guidance that names the commands instead of hand edits.
- Safe handling of GitHub state: record state changes as append-only comments, rewrite an issue body only after re-reading its `updated_at`, use the numeric issue ID where the sub-issue API needs it, require a minimum `gh` version, print only sanitised, truncated text from outside authors, and follow the read-only single-repository token rules of [untrusted-issue-content.md](untrusted-issue-content.md).

**Out of scope**

- A `HUMAN.md` writer, which the maintainer declined on 2026-12-19 because the public human queue moves to issues at each cut and private actions stay in the legacy lane's file.
- `backlog-close`, because the migration ledger records backlog dispositions and the legacy hub takes no new commands between the phases.
- Any change to the legacy hub, which keeps its Markdown records until phase 2 of the V1 cut.
- Live migration, label creation and Project setup, which belong to the V1 cut.

## Risks and open questions

- **Blocking:** Expand in `samata-ml/workflow` after its root cut, once `v1-github-intake-and-adoption.md` is verified ready there, so the label, key and disposition conventions are fixed. Then decide the approval mechanism for public posts and the sandbox network allowance `gh` needs.
- **Non-blocking:** None
