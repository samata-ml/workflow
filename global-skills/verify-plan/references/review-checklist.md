# Review checklist

Independently verify each area with relevant evidence (via `codebase-scout`); skip only when genuinely not applicable and say why.

- [ ] **Problem and current behaviour:** real, correctly described, consistent with repository and specifications.
- [ ] **Outcome and boundaries:** observable goal, explicit out-of-scope work, compatibility and invariants.
- [ ] **Technical approach:** interfaces, state/data flow, algorithmic correctness, design integration, dependency policy and rejected alternatives.
- [ ] **Data responsibility:** privacy/security, input validation, errors, permissions and relevant data leakage/AI-fairness concerns.
- [ ] **User-facing behaviour:** WCAG 2.2 AA accessibility, semantic HTML, browser support, COOP/COEP headers if using `SharedArrayBuffer`, and state transitions where applicable.
- [ ] **Cross-repo contracts:** if consuming `web-ml`, verify exported types, model configs, and worker message schemas match `../web-ml/specification/public-api/` (or `node_modules/web-ml/`).
- [ ] **Repository boundary:** the plan respects the root `AGENTS.md` `## Repository boundary`. A consumer plan delegates computation to the upstream library (with an upstream request where the capability is missing). A library plan states general capabilities, with no consumer-specific vocabulary, defaults or UI assumptions.
- [ ] **Tasks:** correctly ordered Tn IDs, explicit Depends on, bounded code changes, likely paths, small enough for implementation, no hidden architectural decisions.
- [ ] **Acceptance criteria:** positive, negative and boundary behaviours, unambiguous and demonstrable per task.
- [ ] **Tests:** commands exist in `AGENTS.md` `Verification Commands`; expected verification is meaningful; all necessary tests and final checks listed.
- [ ] **Risks:** migrations/backward compatibility, performance, failure recovery, alternative approaches, external dependencies; zero unresolved blocking questions.
- [ ] **Decision:** no blockers/major findings, no critical unknowns, fresh-session review (never the authoring conversation; same agent product and model allowed), actual reviewer identity, metadata and hash recorded.

## Severity

- `BLOCKER`: impossible, dangerous, incompatible or contains unresolved decisions necessary for implementation.
- `MAJOR`: likely incorrect, untestable, missing core boundary case or incomplete critical interface.
- `MINOR`: correctable detail that does not make the plan unsafe or ambiguous.
- `SUGGESTION`: optional enhancement; do not demand it as an approval condition.

Include a **section, file path or command and impact** with each substantive finding.

## Blocking gate

A finding blocks approval only when it states a concrete failure scenario from this list:

- wrong or unsafe behaviour an implementer would build by following the plan;
- a gate, security or independence bypass;
- an acceptance criterion that cannot be verified with registered commands;
- a path or contract mismatch with scouted code;
- missing required coverage;
- an ambiguity where reasonable implementers would materially diverge.

Report every blocking finding in one round. Record any other finding as `Non-blocking:` in the approving history row. On a re-review, do not reopen a recorded decision on unchanged text unless the finding is blocking. `BLOCKER` and `MAJOR` findings are blocking only when they meet this test.
