# Decision checklist

Answer each item or mark it `N/A — {reason}`.

- Which specifications and documentation must change?
- Which public APIs, types and contracts are affected?
- What evidence establishes the changed behaviour and covers credible regressions? Apply the test selection rule below.
- What are the Likely files and Must not touch boundaries? Which task commit IDs apply?
- Which sources support the decisions, and where are they cited?

Also evaluate `specification/decision-checklist.md` in the current repository if it exists. For script changes, cite applicable SCRIPT-01–07 IDs from the [shared script standards](../../../docs/script-standards.md) at the pinned revision and explain inapplicable coverage or local exceptions. Check command registration and readiness before first use, role authority, CLI and artefact compatibility, and applicable tests.

## Proportionate testing

- Start with the changed behaviour, supported inputs and existing tests. Reuse checks that already establish the requirement. Add or update a focused test for a concrete coverage gap. When several inputs exercise the same behaviour, use representative fixtures or an existing parameterised check.
- Choose negative and boundary cases where supported inputs, known regressions or credible material risks warrant them. Weigh likelihood and impact, and err on the side of covering material risks within supported use. Run all required verification and preserve approved criteria, existing tests and explicit repository and domain coverage requirements.
- For a model SVG update limited to shipped assets, check the changed UI behaviour using the added SVGs or representative shipped assets that exercise each changed rendering behaviour. Include a synthetic SVG with 200 nested groups only when a relevant parsing or depth contract, known regression or credible material failure at that depth warrants it in supported use.
- **Planning:** Record the coverage needed for acceptance. If a material question remains after checking the task, tests and contracts, ask the requester about the specific risk and recommend a scope before submitting.
- **Implementation:** Use the existing escalation step when the available evidence leaves material doubt about adding a case or leaving a coverage gap. Ask the requester or maintainer about the specific risk and recommend a scope. Continue independent, authorised work where possible while the affected task awaits a decision.
- **Review:** Look for gaps in required or credible in-scope coverage and for speculative or duplicative cases. Plan reviewers return unresolved coverage questions to the author. Implementation auditors use the existing review or escalation workflow for material findings.
