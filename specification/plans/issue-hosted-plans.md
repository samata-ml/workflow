# Plan lifecycle in GitHub issues

**Status:** stub | **Updated:** 2026-12-19T22:17:56Z
**Authors:** Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-19T22:17:56Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

**Current behaviour:** The plan commands (`plans:review`, `plans:task`, `plans:check`, closure) work on Markdown plan files with a fingerprint, a history sidecar and an index.

**Target behaviour:** After the cut, a plan is an issue, as [v1-github-intake-and-adoption.md](archive/v1-github-intake-and-adoption.md) defines. Commands post a revision comment, record its hash, record reviews and verdicts, set the status label, read tasks for scope checks, link the implementing PRs and close the plan after independent verification. The Project view replaces the index, and the comment trail replaces the history sidecar.

**Why:** Planning keeps the independent-review and exact-revision guarantees after plans leave Git.

## Scope

**In scope (when expanded to `draft`)**

- Post, hash, review, status and close commands for plan issues, with one-line output and idempotent retries.
- Task and scope reading from a plan comment after sanitising, and the PR evidence link to a revision.
- Lapse of an approval when a revision comment is edited or deleted.
- A transition rule for plans in flight as files.

**Out of scope**

- Migrating archived Markdown plans.
- Any change to the legacy hub.

## Risks and open questions

- **Blocking:** Expand in `samata-ml/workflow` after intake is verified ready there. Decide how the closure gate reproduces verification when plan text lives outside Git, and whether closing a plan commits a read-only export of its approved revision so archive citations survive an edited or deleted comment. Recommended: export on close.
- **Non-blocking:** None
