# Synthetic verification profiles

The agent-workflow.md example preserves the hub’s Python-backed legacy root. Each JSON file is an independent, illustrative version 1 inventory, not an adopted consumer configuration. Copy one to `script-verification.json` with `fixture.py` into a disposable standalone fixture and use the shared runner. The Web example uses current package mode; Samata and app use probe mode. Governance deliberately needs no Bun. Datasets metadata remains lightweight. Production owners select and pin their own tools, commands, baseline and evidence.

`fixture.py prerequisite` models the Samata `workflow-records-adoption` T1 verify and command-hook prerequisite: both flags in `prerequisite.json` must be true. `fixture.py owner <revision> <mode>` refuses wrong revision, mode or digest. The fixture is offline, uses no secrets or sibling checkout and never publishes.

## Synthetic adoption records

These values describe disposable fixtures only; they are not publication or owner approvals.

| Owner                | Prior pin                                  | New hub pin                                | Approved fixture revision                  | Local full check                       | CI evidence                                          |
| -------------------- | ------------------------------------------ | ------------------------------------------ | ------------------------------------------ | -------------------------------------- | ---------------------------------------------------- |
| Web fixture owner    | `0000000000000000000000000000000000000000` | `1111111111111111111111111111111111111111` | `aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa` | `python3 script_verification.py --run` | `fixture://web-ci/run-1`, revision and current mode  |
| Samata fixture owner | `0000000000000000000000000000000000000000` | `1111111111111111111111111111111111111111` | `bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb` | `python3 script_verification.py --run` | `fixture://samata-ci/run-1`, revision and probe mode |

Web fixture edits register build, pack and check. Samata fixture adoption first supplies the verify and command-hook prerequisite, then registers build and check; probe and other modes stay distinct. Revert the adoption commit and run `python3 fixture.py legacy` to prove the prior command path. Each owner must replace these synthetic values with their actual reviewed revisions, pin, commands and durable run evidence.
