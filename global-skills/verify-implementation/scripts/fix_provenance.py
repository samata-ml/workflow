"""Pinned, append-only maintainer fix provenance for independent closure.

These records are local workflow evidence, not cryptographic identity proof.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import secrets
import stat
import subprocess
import unicodedata
from functools import lru_cache, wraps

import review_gate
import plan_history
import request_records


AUTH_KEYS = frozenset(
    {
        "schema",
        "slug",
        "fix_oid",
        "parent_oid",
        "tree_oid",
        "main_oid",
        "plan_blob_oid",
        "plan_fingerprint",
        "criterion",
        "criterion_sha256",
        "maintainer",
        "fix_session",
        "reason",
        "supersedes",
        "observed_origins",
    }
)
ATTEST_KEYS = frozenset(
    {
        "schema",
        "slug",
        "fix_oid",
        "authorisation_commit_oid",
        "authorisation_sha256",
        "agent",
        "model",
        "session",
    }
)
HEX256 = re.compile(r"^[0-9a-f]{64}$")
LOCATOR = re.compile(r"^(T[1-9][0-9]*):([1-9][0-9]*)$")
EVIDENCE_NAME = re.compile(
    r"([0-9a-f]{64})\.(record|attestation|disposition|prerequisite|prerequisite-attestation|"
    r"inherited|inherited-attestation|subject-exception|subject-exception-attestation)"
)
SUBJECT_SUFFIXES = (".subject-exception", ".subject-exception-attestation")
MAIN_REF = "refs/heads/main"


def git(*args, binary=False):
    proc = subprocess.run(["git", *args], capture_output=True, check=False)
    if proc.returncode:
        raise ValueError(f"git {' '.join(args)}: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout if binary else proc.stdout.decode("utf-8")


def git_ok(*args):
    return (
        subprocess.run(
            ["git", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ).returncode
        == 0
    )


@contextmanager
def original_history():
    """Keep all transitive Git reads on the original, complete commit graph."""
    key = "GIT_NO_REPLACE_OBJECTS"
    previous = os.environ.get(key)
    os.environ[key] = "1"
    try:
        if git("rev-parse", "--is-shallow-repository").strip() == "true":
            raise ValueError("Closure requires complete Git history; this repository is shallow")
        graft_file = os.environ.get("GIT_GRAFT_FILE") or git(
            "rev-parse", "--path-format=absolute", "--git-path", "info/grafts"
        ).rstrip("\n")
        try:
            with Path(graft_file).open("rb") as stream:
                if any(line.strip() and not line.startswith(b"#") for line in stream):
                    raise ValueError("Closure requires original Git history without grafts")
        except FileNotFoundError:
            pass
        yield
    finally:
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


def subject_pattern(slug):
    return re.compile(rf"^{re.escape(slug)} (T[1-9]\d*|R[1-9]\d*|plan|review|closure|amend): \S")


def oid_width():
    fmt = git("rev-parse", "--show-object-format").strip()
    if fmt not in {"sha1", "sha256"}:
        raise ValueError(f"Unsupported Git object format: {fmt}")
    return 40 if fmt == "sha1" else 64


def oid(value):
    if not isinstance(value, str) or not re.fullmatch(rf"[0-9a-f]{{{oid_width()}}}", value):
        raise ValueError("Expected full lowercase repository-format object ID")
    return value


def digest(value):
    if not isinstance(value, str) or not HEX256.fullmatch(value):
        raise ValueError("Expected lowercase SHA-256 digest")
    return value


def text(value, name):
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or any(unicodedata.category(c) in {"Cc", "Zl", "Zp"} for c in value)
    ):
        raise ValueError(f"Invalid {name}: expected nonempty, trimmed single-line text")
    return value


def session(value):
    text(value, "session")
    if not value.startswith("refs/heads/") or not git_ok("check-ref-format", value):
        raise ValueError("Session must be a valid full symbolic refs/heads/ ref")
    return value


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def sha(data):
    return hashlib.sha256(data).hexdigest()


def no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse(raw, kind):
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid UTF-8 JSON: {exc}") from exc
    keys = AUTH_KEYS if kind == "record" else ATTEST_KEYS
    if (
        not isinstance(obj, dict)
        or set(obj) != keys
        or type(obj.get("schema")) is not int
        or obj["schema"] != 1
    ):
        raise ValueError(f"Invalid {kind} schema or keys")
    if raw != canonical(obj) + b"\n":
        raise ValueError(f"Noncanonical {kind} bytes")
    for key, value in obj.items():
        if key not in {"schema", "supersedes", "observed_origins"}:
            text(value, key)
    for key in (
        ("fix_oid", "parent_oid", "tree_oid", "main_oid", "plan_blob_oid")
        if kind == "record"
        else ("fix_oid", "authorisation_commit_oid")
    ):
        oid(obj[key])
    if kind == "record":
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", obj["plan_fingerprint"]):
            raise ValueError("Invalid plan fingerprint")
        digest(obj["criterion_sha256"])
        if not LOCATOR.fullmatch(obj["criterion"]):
            raise ValueError("Invalid criterion locator")
        session(obj["fix_session"])
        for field in ("supersedes", "observed_origins"):
            entries = obj[field]
            if not isinstance(entries, list):
                raise ValueError(f"{field} must be an array")
            previous = ""
            for entry in entries:
                if not isinstance(entry, dict) or set(entry) != {
                    "digest",
                    "authorisation_origins",
                    "attestation_origins",
                }:
                    raise ValueError(f"Invalid {field} entry")
                d = digest(entry["digest"])
                if d <= previous:
                    raise ValueError(f"{field} digests must be unique and sorted")
                previous = d
                for name in ("authorisation_origins", "attestation_origins"):
                    items = entry[name]
                    if not isinstance(items, list) or (
                        name == "authorisation_origins" and not items
                    ):
                        raise ValueError(f"Invalid {name}")
                    for item in items:
                        oid(item)
                    if items != sorted(set(items)):
                        raise ValueError(f"{name} must be unique and sorted")
    else:
        digest(obj["authorisation_sha256"])
        session(obj["session"])
        if review_gate.resolve_identity(obj["agent"], obj["model"]) != (obj["agent"], obj["model"]):
            raise ValueError("Attestation identity must be canonical")
    return obj


def ancestor(earlier, later):
    return git_ok("merge-base", "--is-ancestor", earlier, later)


def plan_at(rev, path):
    commit = git("rev-parse", "--verify", f"{rev}^{{commit}}").strip()
    content = review_gate.read_revision(commit, path)
    review_gate.check(content, require_ready=True)
    info = review_gate.metadata(content)
    if info["status"] != "implemented":
        raise ValueError("Committed plan must be implemented")
    return content, git("rev-parse", f"{commit}:{path.as_posix()}").strip(), info["digest"]


def criterion(text_value, locator):
    match = LOCATOR.fullmatch(locator)
    if not match:
        raise ValueError("Criterion must be Tn:N")
    task_id, pos = match.group(1), int(match.group(2))
    tasks = review_gate.sections(text_value).get("Implementation tasks", "")
    headings = list(re.finditer(r"^### (T[1-9]\d*)\s+[—-].*$", tasks, re.M))
    matches = [i for i, heading in enumerate(headings) if heading.group(1) == task_id]
    if len(matches) != 1:
        raise ValueError("Criterion task heading missing or duplicated")
    i = matches[0]
    body = tasks[
        headings[i].end() : headings[i + 1].start() if i + 1 < len(headings) else len(tasks)
    ]
    marker = re.search(r"^- \*\*Acceptance criteria:\*\*\s*$", body, re.M)
    if not marker:
        raise ValueError("Acceptance criteria missing")
    tail = body[marker.end() :]
    end = re.search(r"^- \*\*[^\n]+\*\*", tail, re.M)
    if end:
        tail = tail[: end.start()]
    candidates = re.findall(r"^([ \t]+)(- \[[ xX]\].*)$", tail, re.M)
    if not candidates:
        raise ValueError("Acceptance criteria checkboxes missing")
    indent = min(len(spaces.expandtabs(4)) for spaces, _ in candidates)
    lines = [spaces + line for spaces, line in candidates if len(spaces.expandtabs(4)) == indent]
    if pos > len(lines):
        raise ValueError("Acceptance criterion not found")
    return sha(re.sub(r"\[[xX]\]", "[ ]", lines[pos - 1], count=1).encode("utf-8"))


@lru_cache(maxsize=None)
def entry(rev, path):
    result = git("ls-tree", "-z", rev, "--", path, binary=True)
    if not result:
        return None
    parts = result.rstrip(b"\x00").split(b"\t", 1)
    if len(parts) != 2 or parts[1].decode("utf-8") != path:
        raise ValueError(f"Ambiguous Git path {path}")
    mode, kind, blob = parts[0].decode("ascii").split(" ")
    if mode != "100644" or kind != "blob":
        raise ValueError(f"Evidence must be a regular mode-100644 blob: {path}")
    return blob


@lru_cache(maxsize=None)
def evidence_paths(rev, slug):
    root = f"specification/plans/fix-authorisations/{slug}/"
    # A tree-only listing loses deleted evidence entirely. Inspect every visible
    # history edge (including merge parents and the root) so deletion cannot
    # erase a generation from the append-only graph.
    output = git(
        "log",
        "--full-history",
        "-m",
        "--root",
        "--format=",
        "--name-only",
        "--no-renames",
        "-z",
        rev,
        "--",
        root,
        binary=True,
    )
    paths = set()
    for item in output.split(b"\x00"):
        # Git inserts a newline between commit diff sections; repository-relative
        # evidence paths themselves always start with the literal root prefix.
        item = item.lstrip(b"\n")
        if not item:
            continue
        path = item.decode("utf-8")
        if not path.startswith(root):
            raise ValueError("Unexpected path in evidence history")
        paths.add(path)
    return sorted(paths)


@lru_cache(maxsize=None)
def evidence_history(rev, path, fix_oid):
    """Return every independent creation while rejecting mutation on descendant edges."""
    rows = git("rev-list", "--reverse", "--topo-order", "--parents", rev).splitlines()
    states, origins = {}, []
    for row in rows:
        commit, *parents = row.split()
        current = entry(commit, path)
        parent_states = [states.get(parent) for parent in parents]
        existing = [v for v in parent_states if v is not None]
        if existing:
            if current is None or any(value != current for value in existing):
                raise ValueError(f"Evidence changed, deleted or conflicting merge parent: {path}")
        elif current is not None:
            if len(parents) != 1 or not ancestor(fix_oid, commit):
                raise ValueError(
                    f"Evidence origin must be a single-parent descendant of fix: {path}"
                )
            origins.append(commit)
        states[commit] = current
    if not origins:
        raise ValueError(f"Missing evidence creation origin: {path}")
    return sorted(origins)


def fix_directory(slug, fix):
    return f"specification/plans/fix-authorisations/{slug}/{fix}/"


def reject_uncommitted_evidence(slug):
    root = f"specification/plans/fix-authorisations/{slug}/"
    if git("status", "--porcelain", "--untracked-files=all", "--", root).strip():
        raise ValueError("Evidence files must be committed before further operations")


def parent_of(commit):
    result = git("rev-list", "--parents", "-n", "1", commit).split()
    if len(result) != 2:
        raise ValueError(f"Expected a single-parent commit: {commit}")
    return result[1]


def validate_origin_commit(commit, path, expected_subject):
    subject = git("show", "-s", "--format=%s", commit).rstrip("\n")
    changed = git(
        "diff-tree",
        "--no-commit-id",
        "--name-only",
        "--no-renames",
        "-r",
        "-z",
        commit,
        binary=True,
    )
    names = [name.decode("utf-8") for name in changed.split(b"\0") if name]
    if subject != expected_subject or names != [path]:
        raise ValueError(
            f"Evidence origin must commit only {path} with subject {expected_subject!r}"
        )


def read_blob(rev, path):
    blob = entry(rev, path)
    if blob is None:
        raise ValueError(f"Missing committed evidence: {path}")
    return git("cat-file", "blob", blob, binary=True)


def graph_snapshot(rev, slug, fix):
    """Read the evidence graph at one Git revision; validate canonical bytes and origin sets."""
    prefix = fix_directory(slug, fix)
    records = {}
    attestations = {}
    for path in evidence_paths(rev, slug):
        if not path.startswith(prefix):
            continue
        name = path[len(prefix) :]
        match = EVIDENCE_NAME.fullmatch(name)
        if not match:
            raise ValueError(f"Unexpected evidence path: {path}")
        d, kind = match.groups()
        if kind not in {"record", "attestation"}:
            continue
        raw = read_blob(rev, path)
        obj = parse(raw, kind)
        if obj["slug"] != slug or obj["fix_oid"] != fix:
            raise ValueError(f"Evidence slug or fix mismatch: {path}")
        if kind == "record" and sha(canonical(obj)) != d:
            raise ValueError(f"Authorisation digest mismatch: {path}")
        if kind == "attestation" and obj["authorisation_sha256"] != d:
            raise ValueError(f"Attestation digest mismatch: {path}")
        origins = evidence_history(rev, path, fix)
        blob = entry(rev, path)
        for origin in origins:
            if entry(origin, path) != blob or read_blob(origin, path) != raw:
                raise ValueError(f"Evidence origin bytes or mode changed: {path}")
        (records if kind == "record" else attestations)[d] = (obj, origins, path)
    for d in attestations:
        if d not in records:
            raise ValueError(f"Orphan attestation for {d}")
    return records, attestations


def snapshot_entries(records, attestations, only=None):
    return [
        {
            "digest": d,
            "authorisation_origins": records[d][1],
            "attestation_origins": attestations[d][1] if d in attestations else [],
        }
        for d in sorted(records)
        if only is None or d in only
    ]


def graph_heads(records):
    named = set()
    for record, _, _ in records.values():
        for predecessor in record["supersedes"]:
            if predecessor["digest"] not in records:
                raise ValueError("Supersedes references an unknown generation")
            named.add(predecessor["digest"])
    heads = set(records) - named
    if records and not heads:
        raise ValueError("Cyclic authorisation history")
    return heads


def object_identity(fix):
    oid(fix)
    if git("cat-file", "-t", fix).strip() != "commit":
        raise ValueError("Fix OID is not a commit")
    parent = parent_of(fix)
    tree = git("rev-parse", f"{fix}^{{tree}}").strip()
    return parent, tree


def validate_record_at(record, rev, plan, slug, fix):
    parent, tree = object_identity(fix)
    if (
        record["slug"] != slug
        or record["fix_oid"] != fix
        or record["parent_oid"] != parent
        or record["tree_oid"] != tree
    ):
        raise ValueError("Fix object, parent or tree mismatch")
    if not ancestor(fix, rev) or ancestor(fix, record["main_oid"]):
        raise ValueError("Fix must be reachable after the recorded main base")
    if not ancestor(record["main_oid"], rev):
        raise ValueError("Recorded main is not an ancestor")
    content, blob, fp = plan_at(rev, plan)
    if record["plan_blob_oid"] != blob or record["plan_fingerprint"] != fp:
        raise ValueError("Recorded plan blob or approval fingerprint mismatch")
    if record["criterion_sha256"] != criterion(content, record["criterion"]):
        raise ValueError("Recorded acceptance criterion mismatch")


def validate_graph(rev, plan, fix, *, current=False, main=None, for_attestation=False):
    slug = plan.stem
    records, attestations = graph_snapshot(rev, slug, fix)
    for d, (record, origins, path) in records.items():
        for origin in origins:
            validate_origin_commit(origin, path, f"{slug} review: record authorised fix")
            parent = parent_of(origin)
            validate_record_at(record, parent, plan, slug, fix)
            old_records, old_attestations = graph_snapshot(parent, slug, fix)
            expected_observed = snapshot_entries(old_records, old_attestations)
            expected_supersedes = snapshot_entries(
                old_records, old_attestations, graph_heads(old_records)
            )
            if (
                record["observed_origins"] != expected_observed
                or record["supersedes"] != expected_supersedes
            ):
                raise ValueError(f"Authorisation history snapshot mismatch: {d}")
            for old in record["supersedes"]:
                if any(
                    not ancestor(previous, parent)
                    for previous in old["authorisation_origins"] + old["attestation_origins"]
                ):
                    raise ValueError("Superseded origins must be ancestors")
    for d, (attestation, origins, path) in attestations.items():
        for origin in origins:
            validate_origin_commit(origin, path, f"{slug} review: attest authorised fix")
            parent = parent_of(origin)
            before_records, before_attestations = graph_snapshot(parent, slug, fix)
            heads = graph_heads(before_records)
            if heads != {d} or len(before_records[d][1]) != 1 or d in before_attestations:
                raise ValueError("Attestation was not created for a sole unambiguous head")
            record, auth_origins, _ = before_records[d]
            if record["observed_origins"] != snapshot_entries(
                before_records, before_attestations, set(before_records) - {d}
            ):
                raise ValueError("Attestation was created for a stale authorisation history")
            if (
                attestation["authorisation_commit_oid"] != auth_origins[0]
                or attestation["session"] == record["fix_session"]
            ):
                raise ValueError("Attestation origin or independent session mismatch")
            if attestation["authorisation_sha256"] != d or sha(canonical(record)) != d:
                raise ValueError("Attestation does not bind exact authorisation")
    heads = graph_heads(records)
    if current:
        if len(heads) != 1:
            raise ValueError("Expected exactly one current authorisation head")
        d = next(iter(heads))
        record, origins, _ = records[d]
        if len(origins) != 1:
            raise ValueError("Current authorisation has ambiguous origins")
        if record["observed_origins"] != snapshot_entries(
            records, attestations, set(records) - {d}
        ):
            raise ValueError("Current authorisation history snapshot is stale")
        if main is not None and record["main_oid"] != main:
            raise ValueError("Authorisation main base is stale")
        content, _, fp = plan_at(rev, plan)
        if (
            record["plan_fingerprint"] != fp
            or criterion(content, record["criterion"]) != record["criterion_sha256"]
        ):
            raise ValueError("Current approval or criterion has changed")
        if for_attestation:
            if d in attestations:
                raise ValueError("Current authorisation already has an attestation")
        elif d not in attestations or len(attestations[d][1]) != 1:
            raise ValueError("Current authorisation needs exactly one attestation origin")
    return records, attestations, heads


DISPOSITION_KEYS = frozenset(
    {
        "schema",
        "type",
        "slug",
        "fix_oid",
        "parent_oid",
        "tree_oid",
        "main_oid",
        "plan_blob_oid",
        "plan_fingerprint",
        "maintainer",
        "reason",
        "failed_review",
        "replacement_oid",
        "replacement_digest",
        "replacement_origin",
        "rejected_graph",
        "rejected_heads",
        "observed_origins",
        "supersedes",
    }
)


def decision_snapshot(rev, slug, fix, kind):
    result = {}
    prefix = fix_directory(slug, fix)
    for path in evidence_paths(rev, slug):
        if not path.startswith(prefix):
            continue
        name = path[len(prefix) :]
        match = EVIDENCE_NAME.fullmatch(name)
        if not match:
            raise ValueError(f"Unexpected evidence path: {path}")
        d, suffix = match.groups()
        if suffix != kind:
            continue
        raw = read_blob(rev, path)
        try:
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid {kind} JSON") from exc
        if kind != "disposition" or not isinstance(value, dict) or set(value) != DISPOSITION_KEYS:
            raise ValueError(f"Invalid {kind} schema or keys")
        if type(value["schema"]) is not int or value["schema"] != 1 or value["type"] != kind:
            raise ValueError(f"Invalid {kind} schema or type")
        if raw != canonical(value) + b"\n" or sha(canonical(value)) != d:
            raise ValueError(f"Noncanonical or mismatched {kind}: {path}")
        if value["slug"] != slug or value["fix_oid"] != fix:
            raise ValueError(f"Evidence slug or fix mismatch: {path}")
        for field in (
            "fix_oid",
            "parent_oid",
            "tree_oid",
            "main_oid",
            "plan_blob_oid",
            "replacement_oid",
            "replacement_origin",
        ):
            oid(value[field])
        digest(value["replacement_digest"])
        for field in ("maintainer", "reason", "failed_review"):
            text(value[field], field)
        if not isinstance(value["plan_fingerprint"], str) or not re.fullmatch(
            r"sha256:[0-9a-f]{64}", value["plan_fingerprint"]
        ):
            raise ValueError("Invalid plan fingerprint")
        for field in ("rejected_graph", "rejected_heads", "observed_origins", "supersedes"):
            if not isinstance(value[field], list):
                raise ValueError(f"Invalid {field}")
        origins = evidence_history(rev, path, fix)
        result[d] = (value, origins, path)
    return result


def decision_entries(decisions, only=None):
    return [
        {"digest": d, "origins": decisions[d][1]}
        for d in sorted(decisions)
        if only is None or d in only
    ]


def decision_heads(decisions):
    named = set()
    for value, _, _ in decisions.values():
        for item in value["supersedes"]:
            if (
                not isinstance(item, dict)
                or set(item) != {"digest", "origins"}
                or not isinstance(item["digest"], str)
                or item["digest"] not in decisions
            ):
                raise ValueError("Invalid decision supersedes")
            named.add(item["digest"])
    heads = set(decisions) - named
    if decisions and not heads:
        raise ValueError("Cyclic decision history")
    return heads


def disposition_relations(value, rev, plan, *, origin=False):
    fix, replacement = value["fix_oid"], value["replacement_oid"]
    if fix == replacement or not ancestor(fix, replacement) or not ancestor(replacement, rev):
        raise ValueError("Replacement must be a distinct later descendant of the rejected fix")
    if (
        ancestor(fix, value["main_oid"])
        or ancestor(replacement, value["main_oid"])
        or not ancestor(value["main_oid"], rev)
    ):
        raise ValueError("Both fixes must be after the recorded main")
    if object_identity(fix) != (value["parent_oid"], value["tree_oid"]):
        raise ValueError("Rejected fix identity mismatch")
    for candidate in (fix, replacement):
        if not git("show", "-s", "--format=%s", candidate).startswith("fix: "):
            raise ValueError(f"Expected single-parent fix: commit: {candidate}")
        object_identity(candidate)
    records, attestations, heads = validate_graph(rev, plan, fix)
    if not heads or any(d in attestations for d in heads):
        raise ValueError("Rejected fix needs authorisations and no passing head attestation")
    if value["rejected_graph"] != snapshot_entries(records, attestations) or value[
        "rejected_heads"
    ] != sorted(heads):
        raise ValueError("Rejected authorisation graph has changed")
    replacements, _, replacement_heads = validate_graph(
        rev,
        plan,
        replacement,
        current=origin,
        main=value["main_oid"] if origin else None,
        for_attestation=origin,
    )
    d = value["replacement_digest"]
    if (
        replacement_heads != {d}
        or len(replacements[d][1]) != 1
        or replacements[d][1][0] != value["replacement_origin"]
    ):
        raise ValueError("Replacement authorisation is stale or ambiguous")
    replacement_record = replacements[d][0]
    if any(
        (records[h][0]["criterion"], records[h][0]["criterion_sha256"])
        != (replacement_record["criterion"], replacement_record["criterion_sha256"])
        for h in heads
    ):
        raise ValueError("Replacement criterion does not match rejected heads")
    return records, heads, replacement_record


def validate_dispositions(rev, plan, fix, *, current=False, main=None):
    decisions = decision_snapshot(rev, plan.stem, fix, "disposition")
    for d, (value, origins, path) in decisions.items():
        for origin in origins:
            validate_origin_commit(origin, path, f"{plan.stem} review: record fix disposition")
            parent = parent_of(origin)
            content, blob, fp = plan_at(parent, plan)
            if value["plan_blob_oid"] != blob or value["plan_fingerprint"] != fp:
                raise ValueError("Disposition plan approval mismatch at origin")
            prior = decision_snapshot(parent, plan.stem, fix, "disposition")
            if value["observed_origins"] != decision_entries(prior) or value[
                "supersedes"
            ] != decision_entries(prior, decision_heads(prior)):
                raise ValueError(f"Disposition history snapshot mismatch: {d}")
            disposition_relations(value, parent, plan, origin=True)
    heads = decision_heads(decisions)
    if current and decisions:
        if len(heads) != 1:
            raise ValueError(f"Disposition for {fix} needs one current head")
        d = next(iter(heads))
        value, origins, _ = decisions[d]
        if len(origins) != 1 or value["observed_origins"] != decision_entries(
            decisions, set(decisions) - {d}
        ):
            raise ValueError(f"Disposition for {fix} has ambiguous or stale history")
        if value["main_oid"] != main or value["plan_fingerprint"] != plan_at(rev, plan)[2]:
            raise ValueError(f"Disposition for {fix} has stale main or approval")
        disposition_relations(value, rev, plan)
    return decisions, heads


PREREQUISITE_KEYS = frozenset(
    {
        "schema",
        "type",
        "slug",
        "fix_oid",
        "parent_oid",
        "tree_oid",
        "main_oid",
        "plan_blob_oid",
        "plan_fingerprint",
        "maintainer",
        "reason",
        "prerequisite_session",
        "escalation",
        "approval_commit",
        "approval_path",
        "approval_blob",
        "approval_line",
        "approval_text",
        "observed_origins",
        "supersedes",
    }
)
PREREQUISITE_ATTEST_KEYS = frozenset(
    {
        "schema",
        "type",
        "slug",
        "fix_oid",
        "approval_digest",
        "approval_origin",
        "agent",
        "model",
        "session",
        "checked_head",
        "commands",
        "evidence",
    }
)


def prerequisite_snapshot(rev, slug, fix):
    decisions, attestations = {}, {}
    prefix = fix_directory(slug, fix)
    for path in evidence_paths(rev, slug):
        if not path.startswith(prefix):
            continue
        name = path[len(prefix) :]
        match = EVIDENCE_NAME.fullmatch(name)
        if not match:
            raise ValueError(f"Unexpected evidence path: {path}")
        d, kind = match.groups()
        if kind not in {"prerequisite", "prerequisite-attestation"}:
            continue
        raw = read_blob(rev, path)
        try:
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid {kind} JSON") from exc
        keys = PREREQUISITE_KEYS if kind == "prerequisite" else PREREQUISITE_ATTEST_KEYS
        if (
            not isinstance(value, dict)
            or set(value) != keys
            or type(value["schema"]) is not int
            or value["schema"] != 1
            or value["type"] != kind
        ):
            raise ValueError(f"Invalid {kind} schema or keys")
        if raw != canonical(value) + b"\n" or value["slug"] != slug or value["fix_oid"] != fix:
            raise ValueError(f"Noncanonical or mismatched {kind}: {path}")
        oid(value["fix_oid"])
        if kind == "prerequisite":
            if sha(canonical(value)) != d:
                raise ValueError(f"Prerequisite digest mismatch: {path}")
            for field in (
                "parent_oid",
                "tree_oid",
                "main_oid",
                "plan_blob_oid",
                "approval_commit",
                "approval_blob",
            ):
                oid(value[field])
            for field in ("maintainer", "reason", "escalation", "approval_path", "approval_text"):
                text(value[field], field)
            session(value["prerequisite_session"])
            if not isinstance(value["plan_fingerprint"], str) or not re.fullmatch(
                r"sha256:[0-9a-f]{64}", value["plan_fingerprint"]
            ):
                raise ValueError("Invalid prerequisite fingerprint")
            if type(value["approval_line"]) is not int or value["approval_line"] < 1:
                raise ValueError("Approval line must be a positive integer")
            for field in ("observed_origins", "supersedes"):
                if not isinstance(value[field], list):
                    raise ValueError(f"Invalid {field}")
        else:
            if value["approval_digest"] != d:
                raise ValueError(f"Prerequisite attestation digest mismatch: {path}")
            digest(d)
            oid(value["approval_origin"])
            oid(value["checked_head"])
            session(value["session"])
            text(value["agent"], "agent")
            text(value["model"], "model")
            if review_gate.resolve_identity(value["agent"], value["model"]) != (
                value["agent"],
                value["model"],
            ):
                raise ValueError("Attestation identity must be canonical")
            text(value["evidence"], "evidence")
            if not isinstance(value["commands"], list) or not value["commands"]:
                raise ValueError("At least one verification command is required")
            for command in value["commands"]:
                text(command, "command")
        origins = evidence_history(rev, path, fix)
        (decisions if kind == "prerequisite" else attestations)[d] = (value, origins, path)
    if set(attestations) - set(decisions):
        raise ValueError("Orphan prerequisite attestation")
    return decisions, attestations


def prerequisite_entries(decisions, attestations, only=None):
    return [
        {
            "digest": d,
            "origins": decisions[d][1],
            "attestation_origins": attestations[d][1] if d in attestations else [],
        }
        for d in sorted(decisions)
        if only is None or d in only
    ]


def prerequisite_heads(decisions):
    named = set()
    for value, _, _ in decisions.values():
        for item in value["supersedes"]:
            if (
                not isinstance(item, dict)
                or set(item) != {"digest", "origins", "attestation_origins"}
                or not isinstance(item["digest"], str)
                or item["digest"] not in decisions
            ):
                raise ValueError("Invalid prerequisite supersedes")
            named.add(item["digest"])
    heads = set(decisions) - named
    if decisions and not heads:
        raise ValueError("Cyclic prerequisite history")
    return heads


def approval_source(plan, fix, escalation, commit, line):
    oid(commit)
    if commit == fix or not ancestor(fix, commit):
        raise ValueError("Approval commit must strictly descend from the fix")
    plan_text = read_blob(commit, plan.as_posix()).decode("utf-8")
    history = plan_history.sidecar_path(plan, plan_text)
    source = history if history is not None else plan
    raw = read_blob(commit, source.as_posix())
    lines = raw.decode("utf-8").splitlines()
    if type(line) is not int or line < 1 or line > len(lines):
        raise ValueError("Approval history line is outside the committed file")
    if history is None:
        before = "\n".join(lines[:line])
        headings = list(re.finditer(r"^## (.+?)\s*$", before, re.M))
        if not headings or headings[-1].group(1) not in plan_history.HISTORY_SECTIONS:
            raise ValueError("Approval line must be in canonical inline history")
    observed = lines[line - 1]
    text(observed, "approval line")
    if not re.search(rf"(?<![A-Za-z0-9]){re.escape(escalation)}(?![A-Za-z0-9])", observed):
        raise ValueError("Approval line does not name the escalation")
    tokens = re.findall(r"(?<![0-9a-f])[0-9a-f]{7,64}(?![0-9a-f])", observed)
    reachable = git("rev-list", commit).splitlines()
    if not any(
        fix.startswith(token) and [item for item in reachable if item.startswith(token)] == [fix]
        for token in tokens
    ):
        raise ValueError("Approval line does not name the unambiguous exact fix")
    return source.as_posix(), entry(commit, source.as_posix()), observed


def validate_prerequisites(rev, plan, fix, *, current=False, main=None, for_attestation=False):
    decisions, attestations = prerequisite_snapshot(rev, plan.stem, fix)
    for d, (value, origins, path) in decisions.items():
        for origin in origins:
            validate_origin_commit(
                origin, path, f"{plan.stem} review: record verification prerequisite"
            )
            parent = parent_of(origin)
            _, blob, fp = plan_at(parent, plan)
            if value["plan_blob_oid"] != blob or value["plan_fingerprint"] != fp:
                raise ValueError(f"Prerequisite {fix} approval mismatch at origin")
            if object_identity(fix) != (value["parent_oid"], value["tree_oid"]) or not git(
                "show", "-s", "--format=%s", fix
            ).startswith("fix: "):
                raise ValueError(f"Prerequisite {fix} fix identity mismatch")
            if (
                not ancestor(fix, parent)
                or ancestor(fix, value["main_oid"])
                or not ancestor(value["main_oid"], parent)
                or not ancestor(value["approval_commit"], parent)
            ):
                raise ValueError(f"Prerequisite {fix} ancestry mismatch")
            if approval_source(
                plan, fix, value["escalation"], value["approval_commit"], value["approval_line"]
            ) != (value["approval_path"], value["approval_blob"], value["approval_text"]):
                raise ValueError(f"Prerequisite {fix} approval source mismatch")
            old, old_attest = prerequisite_snapshot(parent, plan.stem, fix)
            if value["observed_origins"] != prerequisite_entries(old, old_attest) or value[
                "supersedes"
            ] != prerequisite_entries(old, old_attest, prerequisite_heads(old)):
                raise ValueError(f"Prerequisite {fix} history snapshot mismatch")
    for d, (value, origins, path) in attestations.items():
        for origin in origins:
            validate_origin_commit(
                origin, path, f"{plan.stem} review: attest verification prerequisite"
            )
            parent = parent_of(origin)
            old, old_attest = prerequisite_snapshot(parent, plan.stem, fix)
            if prerequisite_heads(old) != {d} or len(old[d][1]) != 1 or d in old_attest:
                raise ValueError(f"Prerequisite {fix} attestation has ambiguous approval")
            record = old[d][0]
            if (
                record["observed_origins"] != prerequisite_entries(old, old_attest, set(old) - {d})
                or value["approval_origin"] != old[d][1][0]
                or value["checked_head"] != parent
                or value["session"] == record["prerequisite_session"]
            ):
                raise ValueError(f"Prerequisite {fix} attestation is stale or not independent")
            if record["plan_fingerprint"] != plan_at(parent, plan)[2] or not ancestor(
                record["main_oid"], parent
            ):
                raise ValueError(f"Prerequisite {fix} was stale at attestation")
            prerequisite_conflicts(parent, plan, fix)
    heads = prerequisite_heads(decisions)
    if current and decisions:
        if len(heads) != 1:
            raise ValueError(f"Prerequisite {fix} needs one approval head")
        d = next(iter(heads))
        value, origins, _ = decisions[d]
        if len(origins) != 1 or value["observed_origins"] != prerequisite_entries(
            decisions, attestations, set(decisions) - {d}
        ):
            raise ValueError(f"Prerequisite {fix} has stale or ambiguous history")
        if value["main_oid"] != main or value["plan_fingerprint"] != plan_at(rev, plan)[2]:
            raise ValueError(f"Prerequisite {fix} has stale main or approval")
        if for_attestation and d in attestations:
            raise ValueError(f"Prerequisite {fix} already attested")
        if not for_attestation and (d not in attestations or len(attestations[d][1]) != 1):
            raise ValueError(f"Prerequisite {fix} needs exactly one independent attestation")
    return decisions, attestations, heads


def ensure_checkout(plan):
    root = Path(git("rev-parse", "--show-toplevel").strip()).resolve()
    resolved = plan.absolute()
    try:
        rel = resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("Plan must be inside the checkout") from exc
    if resolved.resolve() != resolved or not resolved.is_file():
        raise ValueError("Plan must be a regular path without symlinks")
    if git("status", "--porcelain", "--untracked-files=no").strip():
        raise ValueError("Tracked worktree must be clean")
    branch = git("symbolic-ref", "--quiet", "HEAD").strip()
    if (
        not branch.startswith("refs/heads/")
        or branch == "refs/heads/main"
        or branch.startswith("refs/heads/plan/")
    ):
        raise ValueError("Expected owning session branch")
    plan_ref = f"refs/heads/plan/{plan.stem}"
    try:
        plan_tip = branch_oid(plan_ref)
    except ValueError as error:
        raise ValueError(f"Session is not based on owning plan branch: {error}") from error
    if not ancestor(plan_tip, "HEAD"):
        raise ValueError("Session is not based on owning plan branch")
    committed = git("show", f"HEAD:{rel}", binary=True)
    if resolved.read_bytes() != committed:
        raise ValueError("Plan must match its committed blob")
    return rel, branch


def prerequisite_conflicts(rev, plan, fix):
    reject_existing_subject_role(rev, plan.stem, fix)
    if inherited_snapshot(rev, plan.stem, fix)[0]:
        raise ValueError(f"Prerequisite {fix} conflicts with inherited evidence")
    records, attestations = graph_snapshot(rev, plan.stem, fix)
    dispositions = decision_snapshot(rev, plan.stem, fix, "disposition")
    if records or attestations or dispositions:
        raise ValueError(f"Prerequisite {fix} conflicts with standalone fix evidence")
    prefix = f"specification/plans/fix-authorisations/{plan.stem}/"
    fixes = {oid(path[len(prefix) :].split("/")[0]) for path in evidence_paths(rev, plan.stem)}
    for other in fixes:
        other_decisions, heads = validate_dispositions(rev, plan, other)
        if any(other_decisions[d][0]["replacement_oid"] == fix for d in heads):
            raise ValueError(f"Prerequisite {fix} is an active replacement")


def record_prerequisite(
    plan,
    fix,
    expected_main,
    expected_fp,
    maintainer,
    contributing_session,
    escalation,
    approval_commit,
    approval_line,
    reason,
    supersede,
):
    clear_caches()
    rel, _ = ensure_checkout(plan)
    reject_uncommitted_evidence(rel.stem)
    oid(fix)
    oid(expected_main)
    oid(approval_commit)
    if expected_main != git("rev-parse", "main").strip() or not ancestor(expected_main, "HEAD"):
        raise ValueError("Expected main must match current ancestral main")
    if (
        not ancestor(fix, "HEAD")
        or ancestor(fix, expected_main)
        or not ancestor(approval_commit, "HEAD")
    ):
        raise ValueError("Fix and approval must be reachable after main")
    _, blob, fp = plan_at("HEAD", rel)
    if expected_fp != fp:
        raise ValueError("Expected plan fingerprint does not match approved plan")
    for label, item in (("maintainer", maintainer), ("reason", reason), ("escalation", escalation)):
        text(item, label)
    session(contributing_session)
    prerequisite_conflicts("HEAD", rel, fix)
    decisions, attestations, heads = validate_prerequisites("HEAD", rel, fix)
    if len(supersede) != len(set(supersede)) or set(supersede) != heads:
        raise ValueError("--supersede must name every current prerequisite head exactly once")
    source, source_blob, line_text = approval_source(
        rel, fix, escalation, approval_commit, approval_line
    )
    parent, tree = object_identity(fix)
    if not git("show", "-s", "--format=%s", fix).startswith("fix: "):
        raise ValueError(f"Prerequisite {fix} must have a fix: subject")
    value = {
        "schema": 1,
        "type": "prerequisite",
        "slug": rel.stem,
        "fix_oid": fix,
        "parent_oid": parent,
        "tree_oid": tree,
        "main_oid": expected_main,
        "plan_blob_oid": blob,
        "plan_fingerprint": fp,
        "maintainer": maintainer,
        "reason": reason,
        "prerequisite_session": contributing_session,
        "escalation": escalation,
        "approval_commit": approval_commit,
        "approval_path": source,
        "approval_blob": source_blob,
        "approval_line": approval_line,
        "approval_text": line_text,
        "observed_origins": prerequisite_entries(decisions, attestations),
        "supersedes": prerequisite_entries(decisions, attestations, heads),
    }
    payload = canonical(value)
    path = fix_directory(rel.stem, fix) + sha(payload) + ".prerequisite"
    published(path, payload + b"\n")
    return path


def attest_prerequisite(plan, fix, d, agent, model, verifier_session, commands, evidence):
    clear_caches()
    rel, branch = ensure_checkout(plan)
    reject_uncommitted_evidence(rel.stem)
    oid(fix)
    digest(d)
    session(verifier_session)
    if branch != verifier_session or not ancestor(fix, "HEAD") or ancestor(fix, "main"):
        raise ValueError("Verifier session must match symbolic HEAD and fix must be in main..HEAD")
    prerequisite_conflicts("HEAD", rel, fix)
    decisions, _, heads = validate_prerequisites(
        "HEAD", rel, fix, current=True, main=git("rev-parse", "main").strip(), for_attestation=True
    )
    if heads != {d}:
        raise ValueError(f"Prerequisite {fix} attestation must name the sole approval")
    value, origins, _ = decisions[d]
    if verifier_session == value["prerequisite_session"]:
        raise ValueError("Independent verifier must use a different session")
    agent, model = review_gate.resolve_identity(agent, model)
    if not isinstance(commands, list) or not commands:
        raise ValueError("At least one verification command is required")
    for command in commands:
        text(command, "command")
    text(evidence, "evidence")
    data = {
        "schema": 1,
        "type": "prerequisite-attestation",
        "slug": rel.stem,
        "fix_oid": fix,
        "approval_digest": d,
        "approval_origin": origins[0],
        "agent": agent,
        "model": model,
        "session": verifier_session,
        "checked_head": git("rev-parse", "HEAD").strip(),
        "commands": commands,
        "evidence": evidence,
    }
    path = fix_directory(rel.stem, fix) + d + ".prerequisite-attestation"
    published(path, canonical(data) + b"\n")
    return path


def authorise(
    plan, fix, expected_main, expected_fp, maintainer, fix_session, reason, locator, supersede
):
    clear_caches()
    rel, _ = ensure_checkout(plan)
    reject_uncommitted_evidence(rel.stem)
    oid(fix)
    reject_existing_subject_role("HEAD", rel.stem, fix)
    if inherited_snapshot("HEAD", rel.stem, fix)[0]:
        raise ValueError(f"Fix {fix} already has inherited evidence")
    if prerequisite_snapshot("HEAD", rel.stem, fix)[0]:
        raise ValueError(f"Fix {fix} already has prerequisite evidence")
    oid(expected_main)
    if expected_main != git("rev-parse", "main").strip():
        raise ValueError("Expected main OID does not match current main")
    if not ancestor(expected_main, "HEAD"):
        raise ValueError("Current main must be an ancestor of the session")
    content, blob, fp = plan_at("HEAD", rel)
    if expected_fp != fp:
        raise ValueError("Expected plan fingerprint does not match approved plan")
    text(maintainer, "maintainer")
    text(reason, "reason")
    session(fix_session)
    if not ancestor(fix, "HEAD") or ancestor(fix, "main"):
        raise ValueError("Fix must be a commit in main..HEAD")
    parent, tree = object_identity(fix)
    records, attestations, heads = validate_graph("HEAD", rel, fix)
    if len(supersede) != len(set(supersede)) or set(supersede) != heads:
        raise ValueError("--supersede must name every current head exactly once")
    value = {
        "schema": 1,
        "slug": rel.stem,
        "fix_oid": fix,
        "parent_oid": parent,
        "tree_oid": tree,
        "main_oid": expected_main,
        "plan_blob_oid": blob,
        "plan_fingerprint": fp,
        "criterion": locator,
        "criterion_sha256": criterion(content, locator),
        "maintainer": maintainer,
        "fix_session": fix_session,
        "reason": reason,
        "supersedes": snapshot_entries(records, attestations, heads),
        "observed_origins": snapshot_entries(records, attestations),
    }
    payload = canonical(value)
    d = sha(payload)
    path = fix_directory(rel.stem, fix) + d + ".record"
    parse(payload + b"\n", "record")
    published(path, payload + b"\n")
    return path


def record_disposition(
    plan, fix, replacement, expected_main, expected_fp, maintainer, reason, failed_review, supersede
):
    clear_caches()
    rel, _ = ensure_checkout(plan)
    reject_uncommitted_evidence(rel.stem)
    oid(fix)
    oid(replacement)
    oid(expected_main)
    reject_existing_subject_role("HEAD", rel.stem, fix)
    reject_existing_subject_role("HEAD", rel.stem, replacement)
    if (
        inherited_snapshot("HEAD", rel.stem, fix)[0]
        or inherited_snapshot("HEAD", rel.stem, replacement)[0]
    ):
        raise ValueError("Disposition roles cannot have inherited evidence")
    if (
        prerequisite_snapshot("HEAD", rel.stem, fix)[0]
        or prerequisite_snapshot("HEAD", rel.stem, replacement)[0]
    ):
        raise ValueError("Disposition roles cannot have prerequisite evidence")
    if expected_main != git("rev-parse", "main").strip() or not ancestor(expected_main, "HEAD"):
        raise ValueError("Expected main must match current ancestral main")
    _, blob, fp = plan_at("HEAD", rel)
    if expected_fp != fp:
        raise ValueError("Expected plan fingerprint does not match approved plan")
    for label, item in (
        ("maintainer", maintainer),
        ("reason", reason),
        ("failed review", failed_review),
    ):
        text(item, label)
    records, attestations, heads = validate_graph("HEAD", rel, fix)
    replacements, _, replacement_heads = validate_graph(
        "HEAD", rel, replacement, current=True, main=expected_main, for_attestation=True
    )
    d = next(iter(replacement_heads))
    prior, prior_heads = validate_dispositions("HEAD", rel, fix)
    if len(supersede) != len(set(supersede)) or set(supersede) != prior_heads:
        raise ValueError("--supersede must name every current disposition head exactly once")
    parent, tree = object_identity(fix)
    value = {
        "schema": 1,
        "type": "disposition",
        "slug": rel.stem,
        "fix_oid": fix,
        "parent_oid": parent,
        "tree_oid": tree,
        "main_oid": expected_main,
        "plan_blob_oid": blob,
        "plan_fingerprint": fp,
        "maintainer": maintainer,
        "reason": reason,
        "failed_review": failed_review,
        "replacement_oid": replacement,
        "replacement_digest": d,
        "replacement_origin": replacements[d][1][0],
        "rejected_graph": snapshot_entries(records, attestations),
        "rejected_heads": sorted(heads),
        "observed_origins": decision_entries(prior),
        "supersedes": decision_entries(prior, prior_heads),
    }
    disposition_relations(value, "HEAD", rel)
    if decision_snapshot("HEAD", rel.stem, replacement, "disposition"):
        raise ValueError("Replacement cannot itself have a disposition")
    prefix = f"specification/plans/fix-authorisations/{rel.stem}/"
    checked = set()
    for path in evidence_paths("HEAD", rel.stem):
        parts = path[len(prefix) :].split("/")
        if len(parts) != 2:
            raise ValueError(f"Unexpected evidence path: {path}")
        other = oid(parts[0])
        if other in checked:
            continue
        checked.add(other)
        existing, existing_heads = validate_dispositions("HEAD", rel, other)
        if any(existing[h][0]["replacement_oid"] == fix for h in existing_heads):
            raise ValueError(
                "A replacement cannot itself be rejected while dispositions name it; renew them first"
            )
    payload = canonical(value)
    path = fix_directory(rel.stem, fix) + sha(payload) + ".disposition"
    published(path, payload + b"\n")
    return path


def linked_dispositions(rev, plan, replacement, main):
    prefix = f"specification/plans/fix-authorisations/{plan.stem}/"
    fixes = set()
    for path in evidence_paths(rev, plan.stem):
        pieces = path[len(prefix) :].split("/") if path.startswith(prefix) else []
        if len(pieces) != 2:
            raise ValueError(f"Unexpected evidence path: {path}")
        fixes.add(oid(pieces[0]))
    linked = []
    for fix in sorted(fixes):
        if ancestor(fix, "main"):
            continue
        decisions = decision_snapshot(rev, plan.stem, fix, "disposition")
        heads = decision_heads(decisions)
        if any(decisions[d][0]["replacement_oid"] == replacement for d in heads):
            decisions, heads = validate_dispositions(rev, plan, fix, current=True, main=main)
            linked.append(decisions[next(iter(heads))])
    return linked


def attest(plan, fix, d, agent, model, verifier_session):
    clear_caches()
    rel, branch = ensure_checkout(plan)
    reject_uncommitted_evidence(rel.stem)
    oid(fix)
    digest(d)
    session(verifier_session)
    if not ancestor(fix, "HEAD") or ancestor(fix, "main"):
        raise ValueError("Attested fix must be in main..HEAD")
    if branch != verifier_session:
        raise ValueError("Verifier session must match current symbolic HEAD")
    agent, model = review_gate.resolve_identity(agent, model)
    records, _, heads = validate_graph(
        "HEAD", rel, fix, current=True, main=git("rev-parse", "main").strip(), for_attestation=True
    )
    if heads != {d}:
        raise ValueError("Attestation must name the sole current head")
    record, origins, _ = records[d]
    if verifier_session == record["fix_session"]:
        raise ValueError("Independent verifier must use a different session")
    linked = linked_dispositions("HEAD", rel, fix, git("rev-parse", "main").strip())
    if prerequisite_snapshot("HEAD", rel.stem, fix)[0] or any(
        prerequisite_snapshot("HEAD", rel.stem, item[0]["fix_oid"])[0] for item in linked
    ):
        raise ValueError("Disposition roles cannot have prerequisite evidence")
    if linked and decision_snapshot("HEAD", rel.stem, fix, "disposition"):
        raise ValueError("Replacement must be terminal")
    for disposition, _, _ in linked:
        records_old, _, old_heads = validate_graph("HEAD", rel, disposition["fix_oid"])
        if any(verifier_session == records_old[h][0]["fix_session"] for h in old_heads):
            raise ValueError("Replacement verifier must be independent of rejected fix authors")
    value = {
        "schema": 1,
        "slug": rel.stem,
        "fix_oid": fix,
        "authorisation_commit_oid": origins[0],
        "authorisation_sha256": d,
        "agent": agent,
        "model": model,
        "session": verifier_session,
    }
    payload = canonical(value) + b"\n"
    parse(payload, "attestation")
    path = fix_directory(rel.stem, fix) + d + ".attestation"
    published(path, payload)
    return path


INHERITED_KEYS = frozenset(
    {
        "schema",
        "type",
        "slug",
        "fix_oid",
        "parent_oid",
        "tree_oid",
        "main_oid",
        "plan_blob_oid",
        "approval",
        "maintainer",
        "recording_session",
        "category",
        "owner",
        "source_commit",
        "source_path",
        "source_blob",
        "source_line",
        "source_text",
        "contributors",
        "contributor_sessions",
        "reason",
        "observed_origins",
        "supersedes",
    }
)
INHERITED_ATTEST_KEYS = frozenset(
    {
        "schema",
        "type",
        "slug",
        "fix_oid",
        "approval_digest",
        "approval_origin",
        "agent",
        "model",
        "session",
        "independence",
        "checked_head",
        "commands",
        "evidence",
    }
)


def approval_identity(rev, plan):
    content, blob, fingerprint = plan_at(rev, plan)
    info = review_gate.metadata(content)
    algorithm = review_gate.stamp_algorithm(content, info).__name__
    return blob, {
        "fingerprint": fingerprint,
        "algorithm": algorithm,
        "reviewer": info["verifier"],
        "verified": info["verified"],
        "decision": info["decision"],
    }


def inherited_source(commit, path, line):
    exact_commit(commit, "ownership source")
    text(path, "source path")
    candidate = Path(path)
    if (
        candidate.is_absolute()
        or candidate.as_posix() != path
        or any(p in (".", "..") for p in path.split("/"))
    ):
        raise ValueError("Source must be a canonical repository-relative path")
    row = git("ls-tree", "-z", commit, "--", path, binary=True)
    fields = row.rstrip(b"\0").split(b"\t", 1)
    if len(fields) != 2 or fields[1].decode("utf-8") != path:
        raise ValueError("Source path is missing or ambiguous")
    mode, kind, blob = fields[0].decode("ascii").split()
    if mode not in ("100644", "100755") or kind != "blob":
        raise ValueError("Source must be a regular tracked file")
    lines = git("show", f"{commit}:{path}", binary=True).decode("utf-8").splitlines()
    if type(line) is not int or line < 1 or line > len(lines) or not lines[line - 1].strip():
        raise ValueError("Source line must identify a nonblank line")
    return blob, lines[line - 1]


def inherited_candidate(plan, fix, rev, main):
    exact_commit(main, "main pin")
    parent, tree = object_identity(fix)
    if tree == git("rev-parse", f"{parent}^{{tree}}").strip():
        raise ValueError(f"Inherited {fix}: empty commit is ineligible")
    if not ancestor(fix, rev) or ancestor(fix, main):
        raise ValueError(f"Inherited {fix}: candidate must be in literal main..HEAD")
    subject = git("show", "-s", "--format=%s", fix).strip()
    if re.match(rf"^{re.escape(plan.stem)} (?:T[1-9]\d*|R[1-9]\d*):", subject):
        raise ValueError(f"Inherited {fix}: closing plan work or gate evidence is ineligible")
    paths = git(
        "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", fix
    ).splitlines()
    if any(p.startswith(f"specification/plans/fix-authorisations/{plan.stem}/") for p in paths):
        raise ValueError(f"Inherited {fix}: closing plan gate evidence is ineligible")
    for path in paths:
        if not path.startswith("specification/requests/") or not path.endswith(".md"):
            continue
        old_section, old_owners = request_gate_state(parent, path)
        new_section, new_owners = request_gate_state(fix, path)
        if old_section != new_section and plan.stem in old_owners | new_owners:
            raise ValueError(
                f"Inherited {fix}: closing plan request gate evidence is ineligible: {path}"
            )
    plan_path = plan.as_posix()
    if plan_path in paths:

        def metadata_at(revision):
            if not git_ok("cat-file", "-e", f"{revision}:{plan_path}"):
                return None
            data = git("show", f"{revision}:{plan_path}")
            try:
                info = review_gate.metadata(data)
            except ValueError:
                return None
            return tuple(
                info.get(key)
                for key in (
                    "status",
                    "verifier",
                    "verified",
                    "decision",
                    "digest",
                    "implementation_verified_by",
                    "implementation_verified",
                )
            )

        before, after = metadata_at(parent), metadata_at(fix)
        if (before is not None and after != before) or (
            before is None and after is not None and after[3] == "approved"
        ):
            raise ValueError(f"Inherited {fix}: closing plan gate evidence is ineligible")
        diff = git("diff", "--unified=0", parent, fix, "--", plan_path)
        if re.search(r"(?m)^[+-](?![+-])\s*- \*\*Progress:\*\*", diff):
            raise ValueError(f"Inherited {fix}: closing plan progress is ineligible")
        if before is not None and after is not None:

            def checkbox_states(revision):
                content = git("show", f"{revision}:{plan_path}")
                return {
                    re.sub(r"\[[ xX]\]", "[ ]", line, count=1): bool(re.search(r"\[[xX]\]", line))
                    for line in content.splitlines()
                    if re.match(r"^\s*[-*] \[[ xX]\]", line)
                }

            previous, updated = checkbox_states(parent), checkbox_states(fix)
            if any(previous[key] != updated[key] for key in previous.keys() & updated.keys()):
                raise ValueError(f"Inherited {fix}: closing plan gate completion is ineligible")
            old_sections = review_gate.sections(git("show", f"{parent}:{plan_path}"))
            new_sections = review_gate.sections(git("show", f"{fix}:{plan_path}"))
            if any(
                old_sections.get(section) != new_sections.get(section)
                for section in plan_history.HISTORY_SECTIONS
            ):
                raise ValueError(f"Inherited {fix}: closing plan gate history is ineligible")
    history_path = (plan.parent / "history" / plan.name).as_posix()
    if history_path in paths:
        exists_before = git_ok("cat-file", "-e", f"{parent}:{history_path}")
        before = git("show", f"{parent}:{history_path}") if exists_before else ""
        after = (
            git("show", f"{fix}:{history_path}")
            if git_ok("cat-file", "-e", f"{fix}:{history_path}")
            else ""
        )
        if (
            exists_before
            and any(
                review_gate.sections(before).get(section)
                != review_gate.sections(after).get(section)
                for section in plan_history.HISTORY_SECTIONS
            )
        ) or (not exists_before and history_has_gate_rows(after)):
            raise ValueError(f"Inherited {fix}: closing plan gate history is ineligible")
    return parent, tree


def request_gate_state(rev, path):
    if not git_ok("cat-file", "-e", f"{rev}:{path}"):
        return None, set()
    content = git("show", f"{rev}:{path}").replace("\r\n", "\n")
    matches = list(request_records.DISPOSITIONS.finditer(content))
    if not matches:
        return None, set()
    if len(matches) != 1:
        raise ValueError(f"Ambiguous request gate evidence: {path}")
    _, inventory = request_records.read_inventory(content)
    owners = inventory.get("owners")
    if not isinstance(owners, list) or not all(isinstance(owner, str) for owner in owners):
        raise ValueError(f"Ambiguous request gate owners: {path}")
    found = set(owners)
    items = inventory.get("items")
    if not isinstance(items, list):
        raise ValueError(f"Ambiguous request gate items: {path}")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"Ambiguous request gate item: {path}")
        if "owner" in item and not isinstance(item["owner"], str):
            raise ValueError(f"Ambiguous request gate item owner: {path}")
        if "owners" in item and (
            not isinstance(item["owners"], list)
            or not all(isinstance(owner, str) for owner in item["owners"])
        ):
            raise ValueError(f"Ambiguous request gate item owners: {path}")
        if "owner" in item:
            found.add(item["owner"])
        if "owners" in item:
            found.update(item["owners"])

    def collect(link, _):
        target = (
            link
            if link.startswith("specification/plans/")
            else posixpath.join(posixpath.dirname(path), link)
        )
        target = posixpath.normpath(target)
        if re.fullmatch(r"specification/plans/(?:archive/)?[a-z0-9]+(?:-[a-z0-9]+)*\.md", target):
            found.add(Path(target).stem)
        return link

    request_records.transform_owner_fields(content, collect, Path(path))
    return matches[0].group(0), found


def history_has_gate_rows(content):
    sections = review_gate.sections(content)
    change_log = sections.get("Change log", "")
    for line in change_log.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[1] in {
            "Maintainer amendment",
            "Invalidated approval",
            "Migration returned plan to draft",
        }:
            return True
    for name in ("Implementation and verification log", "Plan review history"):
        for line in sections.get(name, "").splitlines():
            line = line.strip()
            if not line:
                continue
            if not (line.startswith("|") and line.endswith("|")):
                return True
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            normalized = "| " + " | ".join(cells) + " |"
            if normalized == plan_history.TABLE_HEADERS[name] or all(
                re.fullmatch(r":?-+:?", cell) for cell in cells
            ):
                continue
            if all(cell in {"—", "Not started"} for cell in cells):
                continue
            return True
    return False


def exact_commit(value, label):
    oid(value)
    if not git_ok("cat-file", "-t", value) or git("cat-file", "-t", value).strip() != "commit":
        raise ValueError(f"{label} must be an exact commit object: {value}")
    return value


def inherited_diagnostic(actor):
    def decorate(function):
        @wraps(function)
        def checked(plan, fix, *args, **kwargs):
            try:
                return function(plan, fix, *args, **kwargs)
            except (ValueError, OSError, UnicodeError) as error:
                message = str(error)
                responsible = (
                    "verifier"
                    if "verifier must" in message or "inherited-attestation" in message
                    else actor
                )
                raise ValueError(f"Inherited {fix}: {message}; {responsible} must act") from error

        return checked

    return decorate


def inherited_snapshot(rev, slug, fix):
    found = []
    for kind, actor in (("inherited", "maintainer"), ("inherited-attestation", "verifier")):
        try:
            found.append(_inherited_snapshot(rev, slug, fix, kind))
        except (ValueError, OSError, UnicodeError) as error:
            raise ValueError(f"Inherited {fix}: {kind}: {error}; {actor} must act") from error
    decisions, attestations = found[0][0], found[1][1]
    if set(attestations) - set(decisions):
        raise ValueError(f"Inherited {fix}: orphan attestation; verifier must act")
    return decisions, attestations


def _inherited_snapshot(rev, slug, fix, selected_kind):
    decisions, attestations = {}, {}
    prefix = fix_directory(slug, fix)
    for path in evidence_paths(rev, slug):
        if not path.startswith(prefix):
            continue
        name = path[len(prefix) :]
        match = EVIDENCE_NAME.fullmatch(name)
        if not match:
            raise ValueError(f"Unexpected evidence path: {path}")
        d, kind = match.groups()
        if kind != selected_kind:
            continue
        raw = read_blob(rev, path)
        try:
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid {kind}: {path}") from exc
        keys = INHERITED_KEYS if kind == "inherited" else INHERITED_ATTEST_KEYS
        if (
            not isinstance(value, dict)
            or set(value) != keys
            or type(value["schema"]) is not int
            or value["schema"] != 1
            or value["type"] != kind
            or value["slug"] != slug
            or value["fix_oid"] != fix
            or raw != canonical(value) + b"\n"
        ):
            raise ValueError(f"Invalid or mismatched {kind}: {path}")
        oid(fix)
        if kind == "inherited":
            if sha(canonical(value)) != d:
                raise ValueError(f"Inherited {fix}: decision digest mismatch")
            for key in (
                "parent_oid",
                "tree_oid",
                "main_oid",
                "plan_blob_oid",
                "source_commit",
                "source_blob",
            ):
                oid(value[key])
            for key in ("maintainer", "owner", "source_path", "reason"):
                text(value[key], key)
            if (
                not isinstance(value["source_text"], str)
                or not value["source_text"].strip()
                or "\n" in value["source_text"]
                or "\r" in value["source_text"]
            ):
                raise ValueError("Invalid source text")
            session(value["recording_session"])
            if value["category"] not in ("preparation", "dependency", "shared"):
                raise ValueError(f"Inherited {fix}: invalid category")
            approval = value["approval"]
            if not isinstance(approval, dict) or set(approval) != {
                "fingerprint",
                "algorithm",
                "reviewer",
                "verified",
                "decision",
            }:
                raise ValueError(f"Inherited {fix}: invalid approval identity")
            for key in approval:
                text(approval[key], key)
            if type(value["source_line"]) is not int or value["source_line"] < 1:
                raise ValueError("Invalid source line")
            for key in ("contributors", "contributor_sessions", "observed_origins", "supersedes"):
                if not isinstance(value[key], list):
                    raise ValueError(f"Invalid {key}")
            for key in ("observed_origins", "supersedes"):
                previous = ""
                for item in value[key]:
                    if not isinstance(item, dict) or set(item) != {
                        "digest",
                        "origins",
                        "attestation_origins",
                    }:
                        raise ValueError(f"Invalid {key} entry")
                    current = digest(item["digest"])
                    if current <= previous:
                        raise ValueError(f"{key} digests must be sorted and unique")
                    previous = current
                    for field in ("origins", "attestation_origins"):
                        refs = item[field]
                        if not isinstance(refs, list) or (field == "origins" and not refs):
                            raise ValueError(f"Invalid {field}")
                        for ref in refs:
                            oid(ref)
                        if refs != sorted(set(refs)):
                            raise ValueError(f"{field} must be sorted and unique")
            for contributor in value["contributors"]:
                text(contributor, "contributor")
            if not value["contributors"] or value["contributors"] != sorted(
                set(value["contributors"])
            ):
                raise ValueError("Contributors must be nonempty, unique and sorted")
            for ref in value["contributor_sessions"]:
                session(ref)
            if value["contributor_sessions"] != sorted(set(value["contributor_sessions"])):
                raise ValueError("Contributor sessions must be unique and sorted")
        else:
            if value["approval_digest"] != d:
                raise ValueError(f"Inherited {fix}: attestation digest mismatch")
            oid(value["approval_origin"])
            oid(value["checked_head"])
            session(value["session"])
            for key in ("agent", "model", "independence", "evidence"):
                text(value[key], key)
            if review_gate.resolve_identity(value["agent"], value["model"]) != (
                value["agent"],
                value["model"],
            ):
                raise ValueError("Attestation identity must be canonical")
            if not isinstance(value["commands"], list) or not value["commands"]:
                raise ValueError("At least one verification command is required")
            for command in value["commands"]:
                text(command, "command")
        origins = evidence_history(rev, path, fix)
        (decisions if kind == "inherited" else attestations)[d] = (value, origins, path)
    return decisions, attestations


def inherited_conflicts(rev, plan, fix):
    reject_existing_subject_role(rev, plan.stem, fix)
    records, attestations = graph_snapshot(rev, plan.stem, fix)
    prerequisites, prerequisite_attestations = prerequisite_snapshot(rev, plan.stem, fix)
    dispositions = decision_snapshot(rev, plan.stem, fix, "disposition")
    if records or attestations or prerequisites or prerequisite_attestations or dispositions:
        raise ValueError(f"Inherited {fix}: conflicting provenance role; maintainer must resolve")
    prefix = f"specification/plans/fix-authorisations/{plan.stem}/"
    fixes = {oid(path[len(prefix) :].split("/")[0]) for path in evidence_paths(rev, plan.stem)}
    for other in fixes:
        decisions = decision_snapshot(rev, plan.stem, other, "disposition")
        if any(value[0]["replacement_oid"] == fix for value in decisions.values()):
            raise ValueError(f"Inherited {fix}: claimed as replacement; maintainer must resolve")


@inherited_diagnostic("maintainer")
def _validate_inherited_for_plan(
    plan, fix, rev, *, current=False, main=None, for_attestation=False
):
    decisions, attestations = inherited_snapshot(rev, plan.stem, fix)
    for d, (value, origins, path) in decisions.items():
        for origin in origins:
            validate_origin_commit(origin, path, f"{plan.stem} review: record inherited commit")
            parent = parent_of(origin)
            blob, approval = approval_identity(parent, plan)
            if value["plan_blob_oid"] != blob or value["approval"] != approval:
                raise ValueError(
                    f"Inherited {fix}: approval mismatch at origin; maintainer must renew"
                )
            if inherited_candidate(plan, fix, parent, value["main_oid"]) != (
                value["parent_oid"],
                value["tree_oid"],
            ):
                raise ValueError(f"Inherited {fix}: candidate identity mismatch")
            exact_commit(value["source_commit"], "ownership source")
            if not ancestor(value["source_commit"], parent) or inherited_source(
                value["source_commit"], value["source_path"], value["source_line"]
            ) != (value["source_blob"], value["source_text"]):
                raise ValueError(f"Inherited {fix}: ownership source mismatch")
            old, old_attest = inherited_snapshot(parent, plan.stem, fix)
            if value["observed_origins"] != prerequisite_entries(old, old_attest) or value[
                "supersedes"
            ] != prerequisite_entries(old, old_attest, prerequisite_heads(old)):
                raise ValueError(f"Inherited {fix}: stale decision history; maintainer must renew")
            inherited_conflicts(parent, plan, fix)
    for d, (value, origins, path) in attestations.items():
        for origin in origins:
            validate_origin_commit(origin, path, f"{plan.stem} review: attest inherited commit")
            parent = parent_of(origin)
            old, old_attest = inherited_snapshot(parent, plan.stem, fix)
            if prerequisite_heads(old) != {d} or len(old[d][1]) != 1 or d in old_attest:
                raise ValueError(f"Inherited {fix}: ambiguous approval; verifier must attest")
            record = old[d][0]
            if (
                record["observed_origins"] != prerequisite_entries(old, old_attest, set(old) - {d})
                or value["approval_origin"] != old[d][1][0]
                or value["checked_head"] != parent
                or value["session"]
                in [record["recording_session"], *record["contributor_sessions"]]
                or record["approval"] != approval_identity(parent, plan)[1]
            ):
                raise ValueError(
                    f"Inherited {fix}: stale or non-independent attestation; verifier must act"
                )
            inherited_conflicts(parent, plan, fix)
    heads = prerequisite_heads(decisions)
    if current and decisions:
        if len(heads) != 1:
            raise ValueError(f"Inherited {fix}: maintainer must resolve competing decisions")
        d = next(iter(heads))
        value, origins, _ = decisions[d]
        if len(origins) != 1 or value["observed_origins"] != prerequisite_entries(
            decisions, attestations, set(decisions) - {d}
        ):
            raise ValueError(f"Inherited {fix}: stale or ambiguous origins; maintainer must renew")
        if value["main_oid"] != main or value["approval"] != approval_identity(rev, plan)[1]:
            raise ValueError(f"Inherited {fix}: stale main or approval; maintainer must renew")
        inherited_candidate(plan, fix, rev, main)
        if for_attestation and d in attestations:
            raise ValueError(f"Inherited {fix}: already attested")
        if not for_attestation and (d not in attestations or len(attestations[d][1]) != 1):
            raise ValueError(f"Inherited {fix}: verifier must provide one independent attestation")
    return decisions, attestations, heads


def validate_inherited(rev, plan, fix, *, current=False, main=None, for_attestation=False):
    return _validate_inherited_for_plan(
        plan, fix, rev, current=current, main=main, for_attestation=for_attestation
    )


@inherited_diagnostic("maintainer")
def record_inherited(
    plan,
    fix,
    expected_main,
    expected_fp,
    maintainer,
    category,
    owner,
    source_commit,
    source_path,
    source_line,
    contributors,
    contributor_sessions,
    reason,
    supersede,
):
    clear_caches()
    rel, branch = ensure_checkout(plan)
    if git("status", "--porcelain", "--untracked-files=all").strip():
        raise ValueError("Inherited decision requires a clean owning session")
    reject_uncommitted_evidence(rel.stem)
    oid(fix)
    exact_commit(expected_main, "main pin")
    exact_commit(source_commit, "ownership source")
    if expected_main != git("rev-parse", "main").strip():
        raise ValueError(f"Inherited {fix}: maintainer must repin main")
    parent, tree = inherited_candidate(rel, fix, "HEAD", expected_main)
    if not ancestor(source_commit, "HEAD"):
        raise ValueError("Ownership source must be reachable from HEAD")
    blob, approval = approval_identity("HEAD", rel)
    if approval["fingerprint"] != expected_fp:
        raise ValueError("Expected plan fingerprint does not match approval")
    for name, value in (("maintainer", maintainer), ("owner", owner), ("reason", reason)):
        text(value, name)
    if category not in ("preparation", "dependency", "shared"):
        raise ValueError("Invalid inherited category")
    if (
        not contributors
        or len(contributors) != len(set(contributors))
        or len(contributor_sessions) != len(set(contributor_sessions))
    ):
        raise ValueError("Provide unique contributor identities and session refs")
    for value in contributors:
        text(value, "contributor")
    for value in contributor_sessions:
        session(value)
    inherited_conflicts("HEAD", rel, fix)
    decisions, attestations, heads = validate_inherited("HEAD", rel, fix)
    if len(supersede) != len(set(supersede)) or set(supersede) != heads:
        raise ValueError("--supersede must name every current inherited decision head exactly once")
    source_blob, source_text = inherited_source(source_commit, source_path, source_line)
    value = {
        "schema": 1,
        "type": "inherited",
        "slug": rel.stem,
        "fix_oid": fix,
        "parent_oid": parent,
        "tree_oid": tree,
        "main_oid": expected_main,
        "plan_blob_oid": blob,
        "approval": approval,
        "maintainer": maintainer,
        "recording_session": branch,
        "category": category,
        "owner": owner,
        "source_commit": source_commit,
        "source_path": source_path,
        "source_blob": source_blob,
        "source_line": source_line,
        "source_text": source_text,
        "contributors": sorted(contributors),
        "contributor_sessions": sorted(contributor_sessions),
        "reason": reason,
        "observed_origins": prerequisite_entries(decisions, attestations),
        "supersedes": prerequisite_entries(decisions, attestations, heads),
    }
    payload = canonical(value)
    path = fix_directory(rel.stem, fix) + sha(payload) + ".inherited"
    published(path, payload + b"\n")
    return path


@inherited_diagnostic("verifier")
def attest_inherited(
    plan, fix, d, agent, model, verifier_session, independence, commands, evidence
):
    clear_caches()
    rel, branch = ensure_checkout(plan)
    if git("status", "--porcelain", "--untracked-files=all").strip():
        raise ValueError("Inherited attestation requires a clean owning session")
    reject_uncommitted_evidence(rel.stem)
    oid(fix)
    digest(d)
    session(verifier_session)
    if branch != verifier_session:
        raise ValueError("Verifier session must match symbolic HEAD")
    inherited_conflicts("HEAD", rel, fix)
    decisions, _, heads = validate_inherited(
        "HEAD", rel, fix, current=True, main=git("rev-parse", "main").strip(), for_attestation=True
    )
    if heads != {d}:
        raise ValueError(f"Inherited {fix}: verifier must name the sole decision")
    record, origins, _ = decisions[d]
    if verifier_session in [record["recording_session"], *record["contributor_sessions"]]:
        raise ValueError(f"Inherited {fix}: verifier session is not independent")
    agent, model = review_gate.resolve_identity(agent, model)
    text(independence, "independence")
    text(evidence, "evidence")
    if not isinstance(commands, list) or not commands:
        raise ValueError("At least one verification command is required")
    for command in commands:
        text(command, "command")
    value = {
        "schema": 1,
        "type": "inherited-attestation",
        "slug": rel.stem,
        "fix_oid": fix,
        "approval_digest": d,
        "approval_origin": origins[0],
        "agent": agent,
        "model": model,
        "session": verifier_session,
        "independence": independence,
        "checked_head": git("rev-parse", "HEAD").strip(),
        "commands": commands,
        "evidence": evidence,
    }
    path = fix_directory(rel.stem, fix) + d + ".inherited-attestation"
    published(path, canonical(value) + b"\n")
    return path


SUBJECT_RECORD_KEYS = frozenset(
    {
        "schema",
        "type",
        "slug",
        "fix_oid",
        "parent_oid",
        "tree_oid",
        "main_oid",
        "plan_blob_oid",
        "approval",
        "scope",
        "maintainer",
        "recording_session",
        "contributors",
        "contributor_sessions",
        "reason",
        "supersedes",
        "observed_origins",
    }
)
SUBJECT_ATTEST_KEYS = frozenset(
    {
        "schema",
        "type",
        "slug",
        "fix_oid",
        "approval_digest",
        "approval_origin",
        "checked_head",
        "agent",
        "model",
        "session",
        "independence",
        "scope_evidence",
        "commands",
        "evidence",
    }
)


def require_active_subject_plan(plan):
    if plan != Path("specification/plans") / plan.name or not re.fullmatch(
        r"[a-z0-9]+(?:-[a-z0-9]+)*\.md", plan.name
    ):
        raise ValueError("Subject exceptions require the canonical active plan path")


def branch_oid(ref):
    """Resolve the exact branch ref, without Git's revision-name fallback to tags."""
    return exact_commit(git("show-ref", "--verify", "--hash", ref).strip(), ref)


def literal_main():
    return branch_oid(MAIN_REF)


def subject_candidate(plan, fix, rev, main):
    exact_commit(main, "main pin")
    parent, tree = object_identity(fix)
    if not ancestor(fix, rev) or ancestor(fix, main):
        raise ValueError("Candidate must be in literal main..HEAD")
    if subject_pattern(plan.stem).match(git("show", "-s", "--format=%s", fix)):
        raise ValueError("Candidate already has an eligible plan subject")
    raw = git(
        "diff-tree",
        "--name-only",
        "--no-commit-id",
        "--no-renames",
        "-r",
        "-z",
        parent,
        fix,
        binary=True,
    )
    paths = {item.decode("utf-8") for item in raw.split(b"\0") if item}
    if not paths:
        raise ValueError("Empty commit is ineligible")
    excluded = {
        plan.as_posix(),
        (plan.parent / "history" / plan.name).as_posix(),
        (plan.parent / "archive" / plan.name).as_posix(),
        (plan.parent / "archive" / "history" / plan.name).as_posix(),
        "specification/plans/README.md",
    }
    for path in sorted(paths):
        if (
            path.startswith("/")
            or posixpath.normpath(path) != path
            or any(part in {"", ".", ".."} for part in path.split("/"))
        ):
            raise ValueError(f"Unsupported Git path: {path!r}")
        if (
            path in excluded
            or path.startswith(
                ("specification/requests/", "specification/plans/fix-authorisations/")
            )
            or path in {"specification/requests", "specification/plans/fix-authorisations"}
        ):
            raise ValueError(f"Candidate changes excluded workflow path: {path}")
    return parent, tree, paths


def subject_criteria(content, paths, mapping):
    if set(mapping) != paths:
        raise ValueError(
            f"Scope must cover the exact changed path set; missing {sorted(paths - set(mapping))}, "
            f"extra {sorted(set(mapping) - paths)}"
        )
    return {
        path: {locator: criterion(content, locator) for locator in sorted(mapping[path])}
        for path in sorted(paths)
    }


def subject_scope_rows(rows):
    mapping = {}
    for row in rows:
        locator, sep, path = row.partition("=")
        if not sep or not path or not LOCATOR.fullmatch(locator):
            raise ValueError("--scope must be Tn:N=path")
        locators = mapping.setdefault(path, set())
        if locator in locators:
            raise ValueError(f"Duplicate scope entry: {row}")
        locators.add(locator)
    return mapping


def validate_subject_contributors(contributors, sessions):
    for label, values, validate in (
        ("contributors", contributors, lambda value: text(value, "contributor")),
        ("contributor sessions", sessions, session),
    ):
        if not isinstance(values, (list, tuple)):
            raise ValueError(f"Invalid {label}")
        for value in values:
            validate(value)
        if len(values) != len(set(values)):
            raise ValueError(f"Duplicate {label}")
    if not contributors:
        raise ValueError("At least one contributor identity is required")


def validate_subject_attestation(value):
    for key in ("approval_origin", "checked_head"):
        oid(value[key])
    session(value["session"])
    for key in ("agent", "model", "independence", "scope_evidence", "evidence"):
        text(value[key], key)
    if review_gate.resolve_identity(value["agent"], value["model"]) != (
        value["agent"],
        value["model"],
    ):
        raise ValueError("Attestation identity must be canonical")
    if not isinstance(value["commands"], list) or not value["commands"]:
        raise ValueError("At least one verification command is required")
    for command in value["commands"]:
        text(command, "command")


def subject_snapshot(rev, slug, fix):
    decisions, attestations = {}, {}
    prefix = fix_directory(slug, fix)
    for path in evidence_paths(rev, slug):
        if not path.startswith(prefix) or not path.endswith(SUBJECT_SUFFIXES):
            continue
        match = EVIDENCE_NAME.fullmatch(path[len(prefix) :])
        if not match:
            raise ValueError(f"Unexpected subject evidence path: {path}")
        d, kind = match.groups()
        decision = kind == "subject-exception"
        actor = "maintainer" if decision else "verifier"
        try:
            raw = read_blob(rev, path)
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
            keys = SUBJECT_RECORD_KEYS if decision else SUBJECT_ATTEST_KEYS
            if (
                not isinstance(value, dict)
                or set(value) != keys
                or type(value["schema"]) is not int
                or value["schema"] != 1
                or value["type"] != kind
                or value["slug"] != slug
                or value["fix_oid"] != fix
                or raw != canonical(value) + b"\n"
            ):
                raise ValueError(f"Noncanonical or mismatched {kind}: {path}")
            actual = sha(canonical(value)) if decision else value["approval_digest"]
            if actual != d:
                raise ValueError(f"{kind} digest mismatch: {path}")
            if decision and any(
                not isinstance(value[key], list) for key in ("observed_origins", "supersedes")
            ):
                raise ValueError("Invalid subject exception generation lists")
            origins = evidence_history(rev, path, fix)
            if len(origins) != 1:
                raise ValueError(f"Subject exception evidence must have a unique origin: {path}")
        except (ValueError, OSError) as error:
            raise ValueError(f"{error}; {actor} must act") from error
        (decisions if decision else attestations)[d] = (value, origins, path)
    if set(attestations) - set(decisions):
        raise ValueError("Orphan subject exception attestation; verifier must act")
    return decisions, attestations


def subject_conflicts(rev, plan, fix):
    if any(
        path.startswith(fix_directory(plan.stem, fix)) and not path.endswith(SUBJECT_SUFFIXES)
        for path in evidence_paths(rev, plan.stem)
    ):
        raise ValueError("Conflicting provenance role; maintainer must resolve")
    prefix = f"specification/plans/fix-authorisations/{plan.stem}/"
    for path in evidence_paths(rev, plan.stem):
        if not path.endswith(".disposition"):
            continue
        other = oid(path[len(prefix) :].split("/", 1)[0])
        if any(
            row["replacement_oid"] == fix
            for row, _, _ in decision_snapshot(rev, plan.stem, other, "disposition").values()
        ):
            raise ValueError("Conflicting replacement provenance role; maintainer must resolve")


def require_independent_subject_session(record, verifier):
    if verifier in [record["recording_session"], *record["contributor_sessions"]]:
        raise ValueError("Subject exception attestation is not independent; verifier must act")


def validate_subject_scope(record, plan, fix, rev, main):
    parent, tree, paths = subject_candidate(plan, fix, rev, main)
    if (record["parent_oid"], record["tree_oid"]) != (parent, tree):
        raise ValueError("Candidate parent or tree mismatch")
    mapping = record["scope"]
    if not isinstance(mapping, dict) or any(
        not isinstance(locators, dict) or not locators for locators in mapping.values()
    ):
        raise ValueError("Invalid subject exception scope map")
    content, _, _ = plan_at(rev, plan)
    if subject_criteria(content, paths, mapping) != mapping:
        raise ValueError("Subject exception criterion digest mismatch")


def validate_subject_exceptions(rev, plan, fix, *, main=None, for_attestation=False):
    decisions, attestations = subject_snapshot(rev, plan.stem, fix)
    if not decisions:
        return decisions, attestations, set()
    require_active_subject_plan(plan)
    subject_conflicts(rev, plan, fix)
    for value, origins, path in decisions.values():
        for key in ("maintainer", "reason"):
            text(value[key], key)
        session(value["recording_session"])
        validate_subject_contributors(value["contributors"], value["contributor_sessions"])
        for key in ("contributors", "contributor_sessions"):
            if value[key] != sorted(value[key]):
                raise ValueError(f"{key} must be sorted")
        for origin in origins:
            validate_origin_commit(origin, path, f"{plan.stem} review: record subject exception")
            parent = parent_of(origin)
            if (value["plan_blob_oid"], value["approval"]) != approval_identity(parent, plan):
                raise ValueError("Subject exception approval mismatch at origin")
            validate_subject_scope(value, plan, fix, parent, value["main_oid"])
            old, old_attest = subject_snapshot(parent, plan.stem, fix)
            if value["observed_origins"] != prerequisite_entries(old, old_attest) or value[
                "supersedes"
            ] != prerequisite_entries(old, old_attest, prerequisite_heads(old)):
                raise ValueError("Stale subject exception generations; maintainer must renew")
            subject_conflicts(parent, plan, fix)
    for d, (value, origins, path) in attestations.items():
        validate_subject_attestation(value)
        for origin in origins:
            validate_origin_commit(origin, path, f"{plan.stem} review: attest subject exception")
            parent = parent_of(origin)
            old, old_attest = subject_snapshot(parent, plan.stem, fix)
            if prerequisite_heads(old) != {d} or d in old_attest:
                raise ValueError("Ambiguous subject exception approval; verifier must act")
            record = old[d][0]
            if (
                value["checked_head"] != parent
                or value["approval_origin"] != old[d][1][0]
                or record["approval"] != approval_identity(parent, plan)[1]
                or record["observed_origins"]
                != prerequisite_entries(old, old_attest, set(old) - {d})
            ):
                raise ValueError("Stale subject exception attestation origin; verifier must act")
            require_independent_subject_session(record, value["session"])
            validate_subject_scope(record, plan, fix, parent, record["main_oid"])
            subject_conflicts(parent, plan, fix)
    heads = prerequisite_heads(decisions)
    if main is not None:
        if len(heads) != 1:
            raise ValueError("Competing subject exception decisions; maintainer must renew")
        d = next(iter(heads))
        record, _, _ = decisions[d]
        if record["observed_origins"] != prerequisite_entries(
            decisions, attestations, set(decisions) - {d}
        ):
            raise ValueError("Stale subject evidence origins; maintainer must renew")
        if record["main_oid"] != main or record["approval"] != approval_identity(rev, plan)[1]:
            raise ValueError("Stale subject exception main or approval; maintainer must renew")
        validate_subject_scope(record, plan, fix, rev, main)
        if for_attestation and d in attestations:
            raise ValueError("Subject exception already attested; verifier must act")
        if not for_attestation and d not in attestations:
            raise ValueError(
                "Subject exception needs one independent attestation; verifier must act"
            )
    return decisions, attestations, heads


def subject_session(plan):
    clear_caches()
    rel, branch = ensure_checkout(plan)
    require_active_subject_plan(rel)
    if git("status", "--porcelain", "--untracked-files=all").strip():
        raise ValueError("Subject exception requires a clean owning session")
    return rel, branch


def require_subject_pins(head, main, branch):
    if (
        git("rev-parse", "--verify", "HEAD").strip() != head
        or literal_main() != main
        or git("symbolic-ref", "--quiet", "HEAD").strip() != branch
    ):
        raise ValueError("Subject exception checked HEAD, main or session moved")


@original_history()
def record_subject_exception(
    plan,
    fix,
    expected_main,
    expected_fp,
    maintainer,
    scope,
    contributors,
    contributor_sessions,
    reason,
    supersede,
):
    rel, branch = subject_session(plan)
    exact_commit(expected_main, "main pin")
    if literal_main() != expected_main:
        raise ValueError("Expected main has moved; maintainer must repin")
    head = git("rev-parse", "--verify", "HEAD").strip()
    parent, tree, paths = subject_candidate(rel, fix, head, expected_main)
    blob, approval = approval_identity(head, rel)
    if approval["fingerprint"] != expected_fp:
        raise ValueError("Expected plan fingerprint does not match approval")
    text(maintainer, "maintainer")
    text(reason, "reason")
    validate_subject_contributors(contributors, contributor_sessions)
    content, _, _ = plan_at(head, rel)
    mapping = subject_criteria(content, paths, subject_scope_rows(scope))
    subject_conflicts(head, rel, fix)
    decisions, attestations, heads = validate_subject_exceptions(head, rel, fix)
    if len(supersede) != len(set(supersede)) or set(supersede) != heads:
        raise ValueError("--supersede must name every current subject exception head exactly once")
    value = {
        "schema": 1,
        "type": "subject-exception",
        "slug": rel.stem,
        "fix_oid": fix,
        "parent_oid": parent,
        "tree_oid": tree,
        "main_oid": expected_main,
        "plan_blob_oid": blob,
        "approval": approval,
        "scope": mapping,
        "maintainer": maintainer,
        "recording_session": branch,
        "contributors": sorted(contributors),
        "contributor_sessions": sorted(contributor_sessions),
        "reason": reason,
        "observed_origins": prerequisite_entries(decisions, attestations),
        "supersedes": prerequisite_entries(decisions, attestations, heads),
    }
    payload = canonical(value)
    path = fix_directory(rel.stem, fix) + sha(payload) + ".subject-exception"
    published(
        path, payload + b"\n", before_link=lambda: require_subject_pins(head, expected_main, branch)
    )
    return path


@original_history()
def attest_subject_exception(
    plan,
    fix,
    d,
    checked_head,
    agent,
    model,
    verifier_session,
    independence,
    scope_evidence,
    commands,
    evidence,
):
    rel, branch = subject_session(plan)
    oid(fix)
    digest(d)
    exact_commit(checked_head, "checked HEAD")
    session(verifier_session)
    if branch != verifier_session:
        raise ValueError("Verifier session must match symbolic HEAD")
    main = literal_main()
    require_subject_pins(checked_head, main, branch)
    decisions, _, heads = validate_subject_exceptions(
        checked_head, rel, fix, main=main, for_attestation=True
    )
    if heads != {d}:
        raise ValueError("Verifier must name the sole current subject exception decision")
    record, origins, _ = decisions[d]
    require_independent_subject_session(record, verifier_session)
    agent, model = review_gate.resolve_identity(agent, model)
    value = {
        "schema": 1,
        "type": "subject-exception-attestation",
        "slug": rel.stem,
        "fix_oid": fix,
        "approval_digest": d,
        "approval_origin": origins[0],
        "checked_head": checked_head,
        "agent": agent,
        "model": model,
        "session": verifier_session,
        "independence": independence,
        "scope_evidence": scope_evidence,
        "commands": commands,
        "evidence": evidence,
    }
    validate_subject_attestation(value)
    path = fix_directory(rel.stem, fix) + d + ".subject-exception-attestation"
    published(
        path,
        canonical(value) + b"\n",
        before_link=lambda: require_subject_pins(checked_head, main, branch),
    )
    return path


def has_subject_exceptions(rev, slug):
    return any(path.endswith(SUBJECT_SUFFIXES) for path in evidence_paths(rev, slug))


def reject_existing_subject_role(rev, slug, fix):
    prefix = fix_directory(slug, fix)
    if any(
        path.startswith(prefix) and path.endswith(SUBJECT_SUFFIXES)
        for path in evidence_paths(rev, slug)
    ):
        raise ValueError(f"Commit {fix} already has subject exception evidence")


@original_history()
def check_subject_exceptions(plan, base):
    clear_caches()
    rel = plan.absolute().relative_to(Path(git("rev-parse", "--show-toplevel").strip()).resolve())
    slug = rel.stem
    evidence_root = f"specification/plans/fix-authorisations/{slug}/"
    dirty = git("status", "--porcelain", "--untracked-files=all", "--", evidence_root)
    match = re.search(
        rf"{re.escape(evidence_root)}([0-9a-f]{{{oid_width()}}})/[^/\s]+\."
        r"(inherited|inherited-attestation|subject-exception|subject-exception-attestation)(?:\s|$)",
        dirty,
        re.M,
    )
    if match:
        fix, kind = match.groups()
        actor = "verifier" if kind.endswith("-attestation") else "maintainer"
        label = "Inherited" if kind.startswith("inherited") else "Subject exception"
        raise ValueError(f"{label} {fix}: uncommitted {kind} evidence; {actor} must act")
    reject_uncommitted_evidence(slug)
    paths = evidence_paths("HEAD", slug)
    if not paths:
        return set()
    prefix = f"specification/plans/fix-authorisations/{slug}/"
    fixes = set()
    for path in paths:
        pieces = path[len(prefix) :].split("/") if path.startswith(prefix) else []
        if len(pieces) != 2:
            raise ValueError(f"Unexpected evidence path: {path}")
        fixes.add(oid(pieces[0]))
    valid = set()
    subject_fixes = {
        path[len(prefix) :].split("/", 1)[0] for path in paths if path.endswith(SUBJECT_SUFFIXES)
    }
    if subject_fixes:
        try:
            subject_main = literal_main()
        except ValueError as error:
            raise ValueError(
                f"Subject exception {sorted(subject_fixes)[0]}: {error}; maintainer must act"
            ) from error
    else:
        subject_main = None
    try:
        main_oid = subject_main or literal_main()
    except ValueError as error:
        inherited_paths = [
            path for path in paths if path.endswith((".inherited", ".inherited-attestation"))
        ]
        if inherited_paths:
            fix = inherited_paths[0][len(prefix) :].split("/", 1)[0]
            raise ValueError(
                f"Inherited {fix}: literal main is unavailable: {error}; maintainer must act"
            ) from error
        raise
    for fix in sorted(fixes):
        if fix in subject_fixes:
            try:
                if not ancestor(fix, "HEAD"):
                    raise ValueError("Candidate is not reachable from HEAD")
                retired = ancestor(fix, subject_main)
                validate_subject_exceptions(
                    "HEAD", rel, fix, main=None if retired else subject_main
                )
            except (ValueError, OSError) as error:
                message = str(error)
                if "must " not in message:
                    message += "; maintainer must act"
                raise ValueError(f"Subject exception {fix}: {message}") from error
            if not retired:
                valid.add(fix)
            continue
        if not ancestor(fix, "HEAD"):
            if any(
                path.startswith(fix_directory(slug, fix))
                and path.endswith((".inherited", ".inherited-attestation"))
                for path in paths
            ):
                raise ValueError(
                    f"Inherited {fix}: candidate is not reachable from HEAD; maintainer must act"
                )
            raise ValueError("Evidence fix is not reachable from HEAD")
        integrated = ancestor(fix, main_oid)
        inherited, _, _ = validate_inherited(
            "HEAD", rel, fix, current=not integrated, main=main_oid
        )
        if inherited:
            try:
                inherited_conflicts("HEAD", rel, fix)
            except (ValueError, OSError, UnicodeError) as error:
                raise ValueError(
                    f"Inherited {fix}: conflicting provenance: {error}; maintainer must act"
                ) from error
            if not integrated:
                valid.add(fix)
            continue
        prerequisites, _, _ = validate_prerequisites(
            "HEAD", rel, fix, current=not integrated, main=main_oid
        )
        if prerequisites:
            prerequisite_conflicts("HEAD", rel, fix)
        decisions, heads = validate_dispositions(
            "HEAD", rel, fix, current=not integrated, main=main_oid
        )
        if not integrated and decisions:
            value, origins, _ = decisions[next(iter(heads))]
            replacement = value["replacement_oid"]
            if decision_snapshot("HEAD", slug, replacement, "disposition"):
                raise ValueError(f"Replacement {replacement} is not terminal")
            records, attestations, replacement_heads = validate_graph(
                "HEAD", rel, replacement, current=True, main=main_oid
            )
            d = next(iter(replacement_heads))
            attestation, attestation_origins, _ = attestations[d]
            if not all(ancestor(origin, attestation_origins[0]) for origin in origins):
                raise ValueError(f"Replacement {replacement} needs a post-disposition attestation")
            rejected_records, _, rejected_heads = validate_graph("HEAD", rel, fix)
            if any(
                attestation["session"] == rejected_records[h][0]["fix_session"]
                for h in rejected_heads
            ):
                raise ValueError(f"Replacement {replacement} verifier is not independent")
        elif not prerequisites:
            validate_graph(
                "HEAD", rel, fix, current=not integrated, main=main_oid if not integrated else None
            )
        if not integrated:
            valid.add(fix)
    return valid


def clear_caches():
    entry.cache_clear()
    evidence_paths.cache_clear()
    evidence_history.cache_clear()


def published(path, raw, *, before_link=None):
    """Publish via directory-relative no-follow hard link without clobbering."""
    if not all(hasattr(os, attr) for attr in ("O_NOFOLLOW", "O_DIRECTORY")):
        raise ValueError("No-follow directory operations unavailable")
    root = os.open(".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    directory = root
    temp = None
    tempfd = None
    try:
        parts = Path(path).parts
        if not parts or any(p in {"", ".", ".."} for p in parts) or Path(path).is_absolute():
            raise ValueError("Evidence path must be repository-relative")
        for part in parts[:-1]:
            try:
                os.mkdir(part, 0o755, dir_fd=directory)
            except FileExistsError:
                pass
            nextfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            if directory != root:
                os.close(directory)
            directory = nextfd
        temp = ".fix-provenance-" + secrets.token_hex(16)
        tempfd = os.open(
            temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory
        )
        identity = os.fstat(tempfd)
        with os.fdopen(os.dup(tempfd), "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())

        def check_temp():
            observed = os.stat(temp, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(observed.st_mode) or (observed.st_dev, observed.st_ino) != (
                identity.st_dev,
                identity.st_ino,
            ):
                raise ValueError(
                    "Temporary evidence entry was replaced; refusing publication or cleanup"
                )

        check_temp()
        if before_link is not None:
            before_link()
        os.link(temp, parts[-1], src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        check_temp()
        os.unlink(temp, dir_fd=directory)
        temp = None
    except (OSError, NotImplementedError) as exc:
        raise ValueError(f"Cannot safely publish evidence without overwriting: {exc}") from exc
    finally:
        if temp is not None and tempfd is not None:
            try:
                observed = os.stat(temp, dir_fd=directory, follow_symlinks=False)
                current = os.fstat(tempfd)
                if stat.S_ISREG(observed.st_mode) and (observed.st_dev, observed.st_ino) == (
                    current.st_dev,
                    current.st_ino,
                ):
                    os.unlink(temp, dir_fd=directory)
            except OSError:
                pass
        if tempfd is not None:
            os.close(tempfd)
        if directory != root:
            os.close(directory)
        os.close(root)
