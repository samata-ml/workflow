"""Parse versioned request bodies, review attestations and decision receipts."""

from __future__ import annotations

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re

from plan_operations import checked_path
import review_gate
from plan_index import worktree_receipt


RECEIVER_MARKER = "request-intake-format"
BODY_MARKER = "request-body-format"
RECEIPT_MARKER = "request-decision-receipt"
REQUEST_NAME = re.compile(r"(\d{4}-\d\d-\d\d)-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
ITEM_ID = re.compile(r"Q[1-9]\d*")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
STATUS = re.compile(r"^\*\*Status:\*\* (open|planned|declined)(?=[ \t]*(?:\||—|$))", re.MULTILINE)
OWNER_LINE = re.compile(r"^(\*\*Upstream plan:\*\*)[ \t]+(.+)$", re.MULTILINE)
PLAN_LOCATION = r"(?:specification/plans/|(?:\.\./)+plans/)(?:archive/)?[a-z0-9-]+\.md"
VERIFICATION_OWNER = re.compile(r"^\*\*Verification:\*\* Expanded into[ \t]", re.MULTILINE)
PLAN_LINK = re.compile(rf"(\[[^\]\n]+\]\()({PLAN_LOCATION})(\))")
OWNER_REFERENCE = re.compile(rf"{PLAN_LINK.pattern}|(?<!`)`(?P<literal>{PLAN_LOCATION})`(?!`)")
PLAN_TOKEN = re.compile(
    r"(?:specification/plans/|\.\./plans/)[^\s`\[\]()<>\"']*?\.md(?![A-Za-z0-9_-])"
)
DISPOSITIONS = re.compile(
    r"^## Request dispositions[ \t]*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL
)
JSON_BLOCK = re.compile(r"```json\n(.+?)\n```", re.DOTALL)
EVIDENCE = re.compile(r"(?:[a-z0-9-]+@[0-9a-f]{7,64}:)?[A-Za-z0-9_./-]+(?:#[A-Za-z0-9_.:-]+)?")
SOURCE_FIELDS = {
    "delivered": {"evidence"},
    "deferred": {"key", "reason", "source"},
    "withdrawn": {"reason", "evidence"},
    "planned": {"owners"},
    "needs-decision": {"owner", "question"},
}


def fail_duplicate_json(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"Duplicate JSON key {key}")
        data[key] = value
    return data


def parse_json(source: str) -> dict:
    data = json.loads(source, object_pairs_hook=fail_duplicate_json)
    if not isinstance(data, dict):
        raise ValueError("Request record must be a JSON object")
    return data


def checked_name(path: Path) -> str:
    match = REQUEST_NAME.fullmatch(path.name)
    if match is None:
        raise ValueError(f"Invalid request basename: {path.name}")
    date.fromisoformat(match[1])
    return path.stem


def marker(text: str, kind: str, version: int, path: Path) -> bool:
    lines = [line for line in text.splitlines() if re.match(rf"^\s*<!--\s*{kind}\s*:", line)]
    if not lines:
        return False
    if lines != [f"<!-- {kind}: {version} -->"]:
        raise ValueError(f"{path}: invalid or repeated {kind} marker")
    return True


def body_version(text: str, receiver: str, path: Path) -> int:
    adopted = marker(receiver, RECEIVER_MARKER, 2, Path("specification/requests/README.md"))
    if not marker(text, BODY_MARKER, 2, path):
        return 1
    if not adopted:
        raise ValueError(f"{path}: a v2 request requires a v2 receiver")
    lines = text.splitlines()
    if (
        not lines
        or not lines[0].startswith("# ")
        or next((line for line in lines[1:] if line.strip()), None)
        != "<!-- request-body-format: 2 -->"
    ):
        raise ValueError(f"{path}: body format marker must immediately follow the request H1")
    return 2


def request_status(text: str) -> str:
    header = re.split(r"^## ", text, maxsplit=1, flags=re.MULTILINE)[0]
    matches = STATUS.findall(header)
    if len(matches) != 1:
        raise ValueError("Request must have one open, planned or declined Status field")
    return matches[0]


def canonical_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_inventory(text: str) -> tuple[str, dict]:
    text = text.replace("\r\n", "\n")
    matches = list(DISPOSITIONS.finditer(text))
    if len(matches) != 1:
        raise ValueError("Expected exactly one Request dispositions section")
    section = matches[0]
    block = JSON_BLOCK.fullmatch(section[1].strip())
    if block is None:
        raise ValueError("Request dispositions must contain one fenced JSON object")
    return text[: section.start()] + text[section.end() :], parse_json(block[1])


def upstream_value(text: str) -> str | None:
    header = re.split(r"^## ", text, maxsplit=1, flags=re.MULTILINE)[0]
    matches = OWNER_LINE.findall(header)
    if len(matches) > 1:
        raise ValueError("Duplicate Upstream plan fields")
    return matches[0][1].strip() if matches else None


def transform_owner_fields(body: str, replace, path: Path | None = None) -> str:
    """Apply a path replacement to explicit plan references in decision fields."""
    end = re.search(r"^## ", body, re.MULTILINE)
    limit = end.start() if end else len(body)
    header = body[:limit]
    upstream_value(header)  # Reject duplicate ownership declarations.
    lines = []
    for line in header.splitlines(keepends=True):
        upstream = OWNER_LINE.fullmatch(line.rstrip("\n"))
        status = STATUS.match(line)
        field = (
            "Upstream plan"
            if upstream
            else "Status"
            if status and status[1] in {"planned", "declined"}
            else "Verification"
            if VERIFICATION_OWNER.match(line)
            else None
        )
        if field:
            value = upstream[2].strip() if upstream else line
            consumed = (
                ""
                if upstream and re.fullmatch(PLAN_LOCATION, value)
                else (OWNER_REFERENCE if upstream else PLAN_LINK).sub("", value)
            )
            token = PLAN_TOKEN.search(consumed)
            if token:
                raise ValueError(
                    f"{path or '<request>'}: {field} field has unsupported owner reference {token[0]}"
                )
        if upstream:
            value = upstream[2].strip()
            if value != "—":
                if re.fullmatch(PLAN_LOCATION, value):
                    updated = replace(value, False)
                elif OWNER_REFERENCE.search(value) and not re.search(
                    PLAN_LOCATION, OWNER_REFERENCE.sub("", value)
                ):

                    def replace_reference(match):
                        if match["literal"] is not None:
                            return f"`{replace(match['literal'], False)}`"
                        return match[1] + replace(match[2], True) + match[3]

                    updated = OWNER_REFERENCE.sub(replace_reference, value)
                else:
                    raise ValueError(f"Ambiguous Upstream plan field: {value}")
                line = line.replace(value, updated, 1)
        elif (status and status[1] in {"planned", "declined"}) or VERIFICATION_OWNER.match(line):
            line = PLAN_LINK.sub(lambda match: match[1] + replace(match[2], True) + match[3], line)
        lines.append(line)
    return "".join(lines) + body[limit:]


def attestation_digests(body: str, inventory: dict, path: Path | None = None) -> tuple[str, str]:
    body = transform_owner_fields(body, lambda *_: "<plan-location>", path)
    canonical = json.dumps(
        {"owners": inventory["owners"], "items": inventory["items"]},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return canonical_sha(body.replace("\r\n", "\n")), canonical_sha(canonical)


def require_string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Request field {field} must be nonempty text")
    return value


def validate_owners(owners, root: Path | None, *, allow_empty: bool) -> None:
    if (
        not isinstance(owners, list)
        or (not owners and not allow_empty)
        or not all(isinstance(owner, str) and SLUG.fullmatch(owner) for owner in owners)
        or len(owners) != len(set(owners))
    ):
        raise ValueError("Expected unique local owner plan slugs")
    if root is not None:
        for slug in owners:
            plans = root / "specification/plans"
            paths = [
                checked_path(root, path)
                for path in (plans / f"{slug}.md", plans / "archive" / f"{slug}.md")
            ]
            count = sum(path.is_file() for path in paths)
            if (
                count == 2
                and worktree_receipt(paths[0], paths[0].read_bytes().decode("utf-8")) == paths[1]
            ):
                count = 1
            if count != 1:
                raise ValueError(f"Owner plan is missing or ambiguous: {slug}")


def validate_inventory(text: str, path: Path, version: int, root: Path | None = None) -> dict:
    body, inventory = read_inventory(text)
    request_id = checked_name(path)
    state = request_status(body)
    if (
        set(inventory) != {"schema", "owners", "items", "attestation"}
        or type(inventory["schema"]) is not int
        or inventory["schema"] != 1
    ):
        raise ValueError("Invalid request disposition schema")
    owners, items = inventory["owners"], inventory["items"]
    validate_owners(owners, root, allow_empty=state == "declined")
    referenced = set()

    def collect_owner(link, _):
        referenced.add(Path(link).stem)
        return link

    transform_owner_fields(body, collect_owner, path)
    if not referenced.issubset(owners):
        raise ValueError(
            f"{path}: upstream plan references are missing from the disposition owners"
        )
    if not isinstance(items, list) or not items:
        raise ValueError("A request needs at least one disposition item")
    ids = set()
    for row in items:
        if not isinstance(row, dict):
            raise ValueError("Disposition item must be an object")
        item = require_string(row.get("item"), "item")
        passage = require_string(row.get("passage"), "passage")
        disposition = require_string(row.get("state"), "state")
        if not ITEM_ID.fullmatch(item) or item in ids or passage not in body:
            raise ValueError(f"Invalid, duplicate or unsourced request item: {item}")
        if disposition not in SOURCE_FIELDS:
            raise ValueError(f"Unknown disposition for {item}: {disposition}")
        required = {"item", "passage", "state"} | SOURCE_FIELDS[disposition]
        actual = set(row) - ({"human"} if disposition == "needs-decision" else set())
        if required != actual:
            raise ValueError(f"Invalid {disposition} fields for {item}")
        ids.add(item)
        if disposition == "delivered":
            evidence = row["evidence"]
            if (
                not isinstance(evidence, list)
                or not evidence
                or not all(
                    isinstance(ref, str)
                    and EVIDENCE.fullmatch(ref)
                    and not Path(ref.split(":", 1)[-1].split("#", 1)[0]).is_absolute()
                    and ".." not in Path(ref.split(":", 1)[-1].split("#", 1)[0]).parts
                    for ref in evidence
                )
            ):
                raise ValueError(f"Expected implementation evidence for {item}")
        elif disposition == "withdrawn":
            if state != "planned":
                raise ValueError("Withdrawals require a planned request")
            require_string(row["reason"], "reason")
            evidence = row["evidence"]
            if not isinstance(evidence, list) or not evidence:
                raise ValueError(f"Expected withdrawal evidence for {item}")
            for ref in evidence:
                if not isinstance(ref, str) or not EVIDENCE.fullmatch(ref):
                    raise ValueError(f"Invalid withdrawal evidence for {item}")
                match = re.fullmatch(
                    r"([a-z0-9-]+)@([0-9a-f]{40}|[0-9a-f]{64}):([A-Za-z0-9_./-]+)(?:#[A-Za-z0-9_.:-]+)?",
                    ref,
                )
                if not match or any(part in {"", ".", ".."} for part in match[3].split("/")):
                    raise ValueError(f"Invalid withdrawal evidence for {item}")
        elif disposition == "deferred":
            if not SLUG.fullmatch(require_string(row["key"], "key")):
                raise ValueError(f"Invalid backlog key for {item}")
            require_string(row["reason"], "reason")
            if not re.fullmatch(
                rf"[a-z0-9-]+:request/{re.escape(request_id)}#{item}",
                require_string(row["source"], "source"),
            ):
                raise ValueError(f"Deferred source must identify {request_id}#{item}")
        elif disposition == "planned":
            validate_owners(row["owners"], root, allow_empty=False)
            if not set(row["owners"]).issubset(owners):
                raise ValueError(f"Item {item} names an unlisted owner")
        else:
            require_string(row["owner"], "owner")
            require_string(row["question"], "question")
            if "human" in row and not re.fullmatch(
                r"specification/HUMAN\.md#[A-Za-z0-9_.:-]+", require_string(row["human"], "human")
            ):
                raise ValueError(f"Invalid HUMAN.md reference for {item}")
    if version == 2:
        labels = re.findall(r"^[ \t]*- \*\*(Q[1-9]\d*):\*\*", body, re.MULTILINE)
        if set(labels) != ids or len(labels) != len(ids):
            raise ValueError("Version 2 request labels do not match the disposition items")
    attestation = inventory["attestation"]
    fields = {"complete", "reviewer", "utc", "body_sha256", "inventory_sha256"}
    if (
        not isinstance(attestation, dict)
        or fields != set(attestation)
        or attestation["complete"] is not True
    ):
        raise ValueError("Missing complete request review attestation")
    if not all(review_gate.split_identity(require_string(attestation["reviewer"], "reviewer"))):
        raise ValueError("Expected actual reviewer identity in request attestation")
    review_gate.parse_time(require_string(attestation["utc"], "utc"))
    if attestation_digests(body, inventory, path) != (
        attestation["body_sha256"],
        attestation["inventory_sha256"],
    ):
        raise ValueError("Request review attestation does not match the source and inventory")
    return inventory


def receipt(
    path: Path, body: Path, decision: str, session: str | None, location: str, reason: str = ""
) -> bytes:
    request_id = checked_name(path)
    relative = os.path.relpath(body, path.parent)
    fields = {
        "schema": 1,
        "id": request_id,
        "decision": decision,
        "decision_session": session,
        "location": location,
        "body": relative,
    }
    if decision == "declined":
        fields["reason"] = require_string(reason, "decline reason")
    payload = json.dumps(fields, ensure_ascii=False, indent="\t")
    return (
        f"# Request receipt for {request_id}\n\n<!-- request-decision-receipt: 1 -->\n\n"
        f"```json\n{payload}\n```\n\n[Request body]({relative})\n"
    ).encode("utf-8")


def parse_receipt(path: Path, text: str) -> dict:
    if not marker(text, RECEIPT_MARKER, 1, path):
        raise ValueError(f"{path}: missing decision receipt marker")
    request_id = checked_name(path)
    if text.splitlines()[0] != f"# Request receipt for {request_id}":
        raise ValueError(f"{path}: incorrect receipt title")
    blocks = JSON_BLOCK.findall(text)
    if len(blocks) != 1:
        raise ValueError(f"{path}: expected one decision receipt record")
    record = parse_json(blocks[0])
    fields = {"schema", "id", "decision", "decision_session", "location", "body"}
    decision = record.get("decision")
    if decision == "declined":
        fields.add("reason")
        require_string(record.get("reason"), "reason")
    expected = path.parent.parent if path.parent.name == "receipts" else path.parent
    location = record.get("location")
    if (
        set(record) != fields
        or type(record["schema"]) is not int
        or record["schema"] != 1
        or record["id"] != request_id
        or decision not in {"planned", "declined"}
        or location not in {"archived", "active"}
    ):
        raise ValueError(f"{path}: invalid receipt identity or status")
    if location == "active" and path.parent.name != "receipts":
        raise ValueError(f"{path}: only v2 receipts can be active")
    session = record["decision_session"]
    if not isinstance(session, str) or not session.startswith("refs/heads/"):
        if session is not None or path.parent.name == "receipts":
            raise ValueError(f"{path}: invalid decision session")
    body = (expected / "archive" if location == "archived" else expected) / path.name
    relative = os.path.relpath(body, path.parent)
    if record["body"] != relative or re.findall(
        r"^\[Request body\]\((.+)\)$", text, re.MULTILINE
    ) != [relative]:
        raise ValueError(f"{path}: receipt body targets disagree")
    return record
