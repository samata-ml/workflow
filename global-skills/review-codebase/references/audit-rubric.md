# Audit rubric

For each scoped area cite exact verified evidence; record missing evidence as an assessment gap, never a confirmed defect. Ask whether:

- Observable behaviour diverges from public specification or documented acceptance criteria.
- Public API signatures, types, defaults, exports and TSDoc agree with authoritative declarations and prose; distinguish generated projections from their sources.
- Domain invariants and state transitions hold for valid and invalid inputs and persistence boundaries.
- Tests cover positive, negative, cancellation and boundary cases, including important failures.
- Applicable UI behaviour meets WCAG 2.2 AA, including keyboard, focus, semantics and accessible names.
- Privacy, security, permission and data-handling boundaries hold; worker messages, transfers and error contracts agree across endpoints.

Apply the shared core and repository decision checklists when available. Report missing checklists, use these core questions regardless, and mark unavailable domain checks `not assessed — checklist absent`.
