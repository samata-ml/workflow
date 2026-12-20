# History: Shared community files and contribution templates

**Plan:** [../community-health-templates.md](../community-health-templates.md)

## Implementation and verification log

| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |
| ---------- | ---- | ------------- | ----------------------------- |
| —          | —    | —             | Not started                   |

## Plan review history

| Reviewed (UTC) | Agent (model) | Decision | Findings |
| -------------- | ------------- | -------- | -------- |
| 2026-12-20T21:15:52Z | Claude Code (claude-opus-5-5) | changes-requested | BLOCKER: intake tracks contradict v1-github-intake L72 (bug fix also needs accepted issue and failing regression test; PR without accepted issue not reviewed). BLOCKER: DCO guidance omits github-pull-requests-and-ci L71 maintainer exemption and exact author-matching trailer, how an agent-assisted outside commit gets a human sign-off, and how it replaces CONTRIBUTING.md L5 Apache Section 5 terms (governance owns DCO wording). MAJOR: T1 does not say whether the hub adopts live root .github forms, SECURITY.md, CODE_OF_CONDUCT.md and FORKS.md now or only templates/community/, nor sequence the label-existence constraint and Discussions link before adoption (labels are a maintainer step in an unapproved plan). MAJOR: Code of Conduct text and enforcement contact and SECURITY.md supported versions are undecided. MAJOR: acceptance criteria are not verifiable with registered commands; bun run verify discovers no tests under templates/community/ or .github/, nothing validates issue-form YAML, applied labels, links or host paths (scan_root.py exists), and render and inspect has no defined offline procedure or manual evidence obligation. Non-blocking: PR template should reuse the Check:/Review: vocabulary and check names of github-pull-requests-and-ci; changelog credit convention has no target file; release:scan in package.json L22 omits the required root argument; intake and governance contracts are not yet approved. |

## Change log

| When (UTC)           | Change                   | Reason                                                                                                                                            |
| -------------------- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2026-12-18T11:32:33Z | Extracted plan           | Expand the existing community stub with the public templates from the V1 organisation plan.                                                       |
| 2026-12-19T22:12:47Z | Invalidated approval     | Research review: DCO, interim AI paragraph, scaled intake tracks, security reporting, org .github defaults and label prerequisite                 |
| 2026-12-19T22:17:17Z | Research review revision | Added the DCO, interim AI paragraph, bug and feature intake tracks, security reporting, organisation .github defaults and the label prerequisite. |
