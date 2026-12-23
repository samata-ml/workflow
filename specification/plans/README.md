# Implementation plans

Plans follow the [plan lifecycle](../../docs/WORKFLOW.md#the-plan-lifecycle). Use `bun run plans:check` to validate this index.

<!-- dprint-ignore-start -->
| Plan | Status | Authors | Reviewer | Description |
| --- | --- | --- | --- | --- |
| [github-pull-requests-and-ci.md](archive/github-pull-requests-and-ci.md) | archived | Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | Claude Code (claude-opus-5-5) | Fork-safe GitHub CI with phase-1 static checks and DCO, exact-revision review and merge evidence with a PASS/FAIL/NOT RUN grammar, and ruleset setup. |
| [dev-container-migration.md](dev-container-migration.md) | draft | Codex (GPT-6), Codex (gpt-6.2-sol) | — | Standalone contributor Dev Containers and sibling starters, with opt-in desktop SSH, guarded unattended runs and staged V1 retirement of legacy prerequisites. |
| [governance-repository-bootstrap.md](governance-repository-bootstrap.md) | ready-for-review | Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | — | Standalone governance seed with AI policy and DCO handoff slots, principle traceability and immutable policy summary verification. |
| [community-health-templates.md](community-health-templates.md) | ready | Claude Code (claude-opus-5-5), Codex (GPT-6), Claude Code (claude-sonnet-5-5) | Claude Code (claude-opus-5-5) | Shared issue forms with bug and feature tracks, PR template, contribution guidance with DCO and an interim AI paragraph, organisation .github defaults and attribution. |
| [v1-github-intake-and-adoption.md](v1-github-intake-and-adoption.md) | ready-for-review | Codex (GPT-6), Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | — | Public work intake with plans in issues as hash-frozen comments, untrusted-content rules, issue disposition and retry-safe sibling adoption. |
| [v1-workflow-bundle-publication.md](v1-workflow-bundle-publication.md) | ready-for-review | Codex (GPT-6), Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | — | Protected, signed OCI and workflow bundle publication with immutable consumer pins and a clone-local install that never loads fork agent configuration. |
| [v1-conformance-gate.md](v1-conformance-gate.md) | ready-for-review | Codex (GPT-6), Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | — | Human-owned conformance tests with a static stage and principle-ID binding, enforced by an installed GitHub App on PRs and releases. |
| [work-item-commands.md](work-item-commands.md) | stub | Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | — | gh-backed work:add, work:list and work:close commands for samata-ml/workflow, with one-line output, idempotent by stable key and draft-first for public posts. |
| [v1-sibling-cuts.md](v1-sibling-cuts.md) | stub | Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | — | From samata-ml/workflow: the phase-1 web-ml cut with npm distribution, then governance, conformance, the app cut, datasets adoption and legacy hub retirement. |
| [public-repository-hardening.md](public-repository-hardening.md) | stub | Claude Code (claude-sonnet-5-5) | — | Settings baseline for every public repository and a read-only audit command, expanded in samata-ml/workflow after its root cut. |
| [untrusted-issue-content.md](untrusted-issue-content.md) | stub | Claude Code (claude-sonnet-5-5) | — | Shared sanitiser, readiness check and token rules so outside issue text is treated as data, expanded in samata-ml/workflow. |
| [issue-hosted-plans.md](issue-hosted-plans.md) | stub | Claude Code (claude-sonnet-5-5) | — | Plan lifecycle in GitHub issues: hash-frozen revision comments, reviews, status labels and closure, expanded in samata-ml/workflow. |
| [pull-request-only-main.md](archive/pull-request-only-main.md) | archived | Claude Code (claude-opus-5-5) | Claude Code (claude-opus-5-5) | Pull-request lane declared by .github/pr-evidence.json on main: no wrapper moves main, closure on plan/<slug> before the PR, maintainer pushes and merges with PR-Evidence, ancestry proves integration, closure-shaped scan tests and the Check URL rule. |
<!-- dprint-ignore-end -->
