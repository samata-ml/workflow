# Maintainer decision record

After two review rounds, report each unresolved finding with its approved criterion, evidence, impact, attempted remediation, verification results and a precise decision needed. Keep the plan's status unchanged until resolved.

If the maintainer chooses a standalone correction before closure, record the exact committed fix, its authoring session and the fingerprint-protected `Tn:N` acceptance criterion it restores. Hand off the pinned maintainer-only `authorize-fix` command and the separate commit described in [the maintainer workflow](../../../docs/WORKFLOW.md#maintainer-authorised-standalone-fixes). A fresh verifier must independently review the committed correction and authorisation and attest it from a different session. This evidence does not extend the two-round limit, change normative scope or authenticate a person's identity; if requirements need to change, return to the owning specification workflow.

Separately owned inherited preparation, dependency and shared work uses the distinct [inherited-commit procedure](../../../docs/WORKFLOW.md#inherited-commits), not a standalone-fix record. Each exact commit requires a maintainer decision and an independent passing attestation.

For ordinary plan-owned commits whose subjects fail closure, hand off the pinned [subject exception commands](../../../docs/WORKFLOW.md#plan-owned-commit-subject-exceptions). The maintainer must account for every changed path and its approved criteria. A fresh verifier examines each full change and records a separate passing attestation at the checked HEAD. Return any uncovered scope to the owning specification workflow.
