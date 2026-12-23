# Contributing to {{REPOSITORY_NAME}}

## Reporting and proposing

Use the Issues tab to report a bug or propose a change. A bug report states the release tag or commit you used and enough detail to reproduce it. A feature proposal states the outcome you want, its scope and the alternatives you considered. Keep credentials and private records out of public reports. Report a vulnerability through [SECURITY.md](SECURITY.md), not an issue. Raise an idea that is not yet a proposal in the organisation Discussions, in the Ideas category.

A maintainer labels an issue `accepted` when its scope is approved. No pull request is reviewed without an `accepted` issue. A bug fix pull request also includes a failing regression test that the fix makes pass.

## Working from a fork

Fork the repository, make a branch and open a pull request against the default branch. [FORKS.md](FORKS.md) sets out the terms for forks.

## Licence and contribution terms

The project's original work is distributed under the Apache License 2.0 (see the `LICENSE` file). Contributions are covered by the submission terms in Section 5 of that licence. The DCO sign-off additionally certifies that you have the right to submit the contribution. Retain applicable attribution and identify any third-party material and its terms when proposing a change.

## Developer Certificate of Origin

Every commit is signed off under the [Developer Certificate of Origin 1.1](https://developercertificate.org/). When the governance repository releases its AI policy, which carries the DCO wording, the pinned release of that policy replaces this link. Sign off with `git commit -s`. The trailer must read exactly `Signed-off-by: <author name> <<author email>>` and match the commit author.

Agents never add the trailer. If you used an agent, review its commits yourself, then sign them off with `git rebase --signoff <base>` before you open the pull request. A pull request opened by a listed maintainer is exempt only for commits authored with a listed maintainer email.

## AI assistance

AI assistance is allowed. The human contributor is accountable for every line submitted. Disclose substantial assistance in the pull request, together with the evidence that verified the result. Agents never sign off.

## Pull requests

Fill in the pull request template: the owning issue, the evidence block with one row per required check, the DCO statement and the AI-assistance disclosure.

## Credit

Contributors are credited by GitHub login in the release notes of the release that ships their change.

## Code of conduct

Take part under the [Code of Conduct](CODE_OF_CONDUCT.md).

{{REPOSITORY_GUIDANCE}}
