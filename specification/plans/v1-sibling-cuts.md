# V1 sibling cuts after the workflow hub

**Status:** stub | **Updated:** 2026-12-19T22:17:56Z
**Authors:** Claude Code (claude-opus-5-5), Claude Code (claude-sonnet-5-5) | **Created:** 2026-12-19T18:13:51Z
**Verified by:** — | **Verified:** — | **Verification:** pending
**Verified hash:** —
**Implementation verified by:** — | **Implementation verified:** —

## Goal

**Current behaviour:** the V1 organisation plan defines the two-phase master sequence and cuts the `samata-ml/workflow` root from the legacy hub. No plan owns the operator handoff and evidence for the later cuts.

**Target behaviour:** From `samata-ml/workflow`, the maintainer gets reviewed cut instructions and evidence for the `samata-ml/web-ml` cut with its scoped npm distribution in phase 1. Phase 2 follows: governance pin adoption, conformance activation, the `samata-ml/app` cut, datasets adoption and retirement of the legacy hub.

**Why:** The library can go public on the new workflow as soon as the hub is ready, and the rest follows in a fixed order.

## Scope

**In scope (when expanded to `draft`)**

- Phase 1.2: a reviewed parentless `samata-ml/web-ml` root from the current library checkout, adopting the workflow pin with a clone-local install, passing the repository settings baseline, giving open work a ledger disposition and publishing to npm through trusted publishing with provenance from a protected environment, with a package `files` allowlist check and lockfile-strict installs that disable lifecycle scripts. The new clone lives under a parent directory separate from the legacy checkouts.
- Phase 2: master sequence rows 2.1 to 2.4 of the V1 cut, including moving `samata-ml` from the legacy hub to the workflow pin.

**Out of scope**

- The library's own package and release changes, which the `web-ml` repository owns through its request `specification/requests/2026-12-18-v1-package-distribution.md`.
- The `samata-ml/workflow` root cut, which the V1 organisation plan delivers.

## Risks and open questions

- **Blocking:** Expand in `samata-ml/workflow` after its root cut, which carries this stub. Expand the `web-ml` cut first. Phase 2 needs the governance and conformance plans implemented there.
- **Non-blocking:** None
