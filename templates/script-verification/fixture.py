"""Offline synthetic consumer workflow; never contacts a service."""

import hashlib
import json
from pathlib import Path
import sys

root = Path.cwd()
counts_path = root / "counts.json"
counts = json.loads(counts_path.read_text()) if counts_path.exists() else {}
action = sys.argv[1]
counts[action] = counts.get(action, 0) + 1
counts_path.write_text(json.dumps(counts, sort_keys=True))
if action == "build":
    mode = sys.argv[2]
    data = f"synthetic {mode} artifact".encode()
    (root / "artifact.bin").write_bytes(data)
    (root / "artifact.json").write_text(
        json.dumps(
            {"revision": "fixture-rev-1", "mode": mode, "digest": hashlib.sha256(data).hexdigest()}
        )
    )
elif action == "owner":
    revision, mode = sys.argv[2:4]
    record = json.loads((root / "artifact.json").read_text())
    valid = record == {
        "revision": revision,
        "mode": mode,
        "digest": hashlib.sha256((root / "artifact.bin").read_bytes()).hexdigest(),
    }
    print("owner evidence: " + ("pass" if valid else "refused"))
    sys.exit(0 if valid else 1)
elif action == "pack":
    data = (root / "artifact.bin").read_bytes()
    (root / "package.tar").write_bytes(data)
elif action in ("check", "legacy"):
    print(f"{action}: pass")
elif action == "prerequisite":
    path = root / "prerequisite.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    valid = state.get("verify") is True and state.get("command_hook") is True
    print("prerequisite: " + ("pass" if valid else "refused"))
    sys.exit(0 if valid else 1)
else:
    raise SystemExit(f"unknown action: {action}")
