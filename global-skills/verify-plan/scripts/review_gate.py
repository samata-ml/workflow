#!/usr/bin/env python3
"""Review provenance and content-fingerprint gate for Markdown implementation plans.

Uses Python's standard library only. Provides tamper/staleness detection for
reviewed plan text across Prettier formatting and supports the full lifecycle:
stub -> draft -> ready-for-review -> ready -> implemented -> archived.
"""

from __future__ import annotations

import argparse
import difflib
from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import shlex
import sys

STATUS = re.compile(
    r"^\*\*Status:\*\* (stub|draft|ready-for-review|ready|implemented|archived) \| \*\*Updated:\*\* (\S+)$"
)
CREATED = re.compile(r"^\*\*(?:Created by|Authors):\*\* (.+?) \| \*\*Created:\*\* (\S+)$")
VERIFIED = re.compile(
    r"^\*\*Verified by:\*\* (.+?) \| \*\*Verified:\*\* (\S+) \| "
    r"\*\*Verification:\*\* (pending|changes-requested|approved)$"
)
FINGERPRINT = re.compile(r"^\*\*Verified hash:\*\* (—|sha256:[0-9a-f]{64})$")
SECTION = re.compile(r"^## (.+)$", re.MULTILINE)
TASK_PROGRESS = re.compile(r"^- \*\*Progress:\*\* \[[ xX]\] .+$")
CHECKBOX = re.compile(r"^(\s*- )\[[ xX]\](\s+.*)$")
TABLE_SEP_CELL = re.compile(r"^:?-{2,}:?$")
NORMATIVE = (
    "Goal",
    "Scope",
    "Codebase context",
    "Technical decisions",
    "Implementation tasks",
    "Verification and definition of done",
    "Risks and open questions",
)
REVIEW_HEADING = "## Plan review history"
REVIEW_TABLE_HEADER_NORM = "| Reviewed (UTC) | Agent (model) | Decision | Findings |"


from markdown_literals import (
    INLINE,
    REFERENCE,
    inline_links,
    link_spans,
    literal_evidence,
    literal_mask,
    reference_label,
    relative_target,
)
from plan_structure import check_structure
from plan_index import (
    cells as index_cells,
    index_path,
    parse as parse_index,
    require_row,
    rewrite,
    worktree_receipt,
    receipt_destination,
)
import plan_history
from plan_operations import Change, assert_readable, operation, plan_root, read_bytes


def parse_time(value: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.utcoffset() is None or dt.utcoffset().total_seconds() != 0:
            raise ValueError("not UTC")
        return dt
    except ValueError as exc:
        raise ValueError(f"Invalid UTC timestamp: {value}") from exc


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def reject_reserved(path: Path) -> None:
    if path.parts[-3:] == ("specification", "plans", "BACKLOG.md"):
        raise ValueError(f"{path} is the project backlog")


def read(path: Path) -> str:
    reject_reserved(path)
    if not path.is_file():
        raise ValueError(f"Plan not found: {path}")
    text = path.read_bytes().decode("utf-8")
    destination = worktree_receipt(path, text)
    if destination:
        raise ValueError(f"{path} is an archive receipt; use {destination}")
    return plan_history.combine(path, text.replace("\r\n", "\n"))[0]


def read_revision(rev: str, plan: Path) -> str:
    """Read a committed plan as UTF-8 text from Git, without touching the working tree."""
    name = str(plan)
    label = f"{rev or '<empty>'}:{name}"
    if not rev or rev.startswith("-"):
        raise ValueError(f"Invalid revision for {label}")
    parts = name.split("/")
    if plan.is_absolute() or ".." in parts or not name or "\\" in name:
        raise ValueError(f"Plan path must be repository-relative without '..' for {label}")

    def git(*argv: str) -> bytes:
        try:
            done = subprocess.run(["git", *argv], capture_output=True, check=False)
        except OSError as exc:
            raise ValueError(f"Git unavailable reading {label}: {exc}") from exc
        if done.returncode != 0:
            detail = done.stderr.decode("utf-8", "replace").strip().splitlines()
            raise ValueError(f"Cannot read {label}: {detail[0] if detail else 'git failed'}")
        return done.stdout

    entries = [e for e in git("ls-tree", "-z", rev, "--", name).split(b"\0") if e]
    if len(entries) != 1:
        raise ValueError(f"Plan not found at {label}")
    mode = entries[0].split(b" ", 1)[0]
    if mode != b"100644":
        raise ValueError(
            f"Plan at {label} is not a regular file (mode {mode.decode('ascii', 'replace')})"
        )
    try:
        text = git("cat-file", "blob", f"{rev}:{name}").decode("utf-8")

        def read_blob(candidate: Path) -> str | None:
            entries = [e for e in git("ls-tree", "-z", rev, "--", str(candidate)).split(b"\0") if e]
            if len(entries) != 1 or entries[0].split(b" ", 1)[0] != b"100644":
                return None
            return git("cat-file", "blob", f"{rev}:{candidate}").decode("utf-8")

        destination = receipt_destination(plan, text, read_blob)
        if destination:
            raise ValueError(f"{plan} is an archive receipt; use {destination}")
        text = text.replace("\r\n", "\n")
        sidecar = plan_history.sidecar_path(plan, text)
        if sidecar is None:
            return text
        committed = read_blob(sidecar)
        if committed is None:
            raise ValueError(f"Plan history sidecar not found at {rev}:{sidecar}")
        return plan_history.combine(plan, text, committed.replace("\r\n", "\n"))[0]
    except UnicodeDecodeError as exc:
        raise ValueError(f"Plan at {label} is not valid UTF-8") from exc


def legacy_archive(text: str, path: Path) -> bool:
    """Recognise legacy archives without downgrading malformed v2 headers."""
    lines = text.splitlines()
    header = []
    for line in lines[1:]:
        if line.startswith("## "):
            break
        header.append(line)
    has_implementation_marker = any(
        re.match(r"^\*\*Implementation verified(?: by)?:\*\*", line) for line in header
    )
    has_authors = any(line.startswith("**Authors:**") for line in header)
    # An immediate four-line legacy header can use either historical author label.
    # A blank after the title with Authors is v2-shaped even if its fifth line is missing.
    legacy_authors = False
    if (
        len(lines) > 2
        and lines[1].startswith("**Status:**")
        and lines[2].startswith("**Authors:**")
    ):
        try:
            metadata_legacy(text)
            legacy_authors = True
        except ValueError:
            pass
    return (
        path.parent.name == "archive"
        and bool(lines)
        and lines[0].startswith("# ")
        and any(re.match(r"^\*\*Status:\*\* archived(?:\s|$)", line, re.I) for line in lines[1:10])
        and not has_implementation_marker
        and (not has_authors or legacy_authors)
    )


def _metadata_line_indices(lines: list[str]) -> tuple[int, int, int, int]:
    """Locate the 4 metadata lines immediately after H1 (allowing one optional blank line)."""
    if not lines or not lines[0].startswith("# "):
        raise ValueError("Plan requires an H1 title on line 1")
    idx = 1
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx + 3 >= len(lines):
        raise ValueError(
            "Plan requires Status, Created by/Authors, Verified by, and Verified hash metadata lines"
        )
    return idx, idx + 1, idx + 2, idx + 3


def metadata_legacy(text: str) -> dict[str, str]:
    lines = text.splitlines()
    i0, i1, i2, i3 = _metadata_line_indices(lines)
    matches = [
        STATUS.fullmatch(lines[i0]),
        CREATED.fullmatch(lines[i1]),
        VERIFIED.fullmatch(lines[i2]),
        FINGERPRINT.fullmatch(lines[i3]),
    ]
    if any(m is None for m in matches):
        raise ValueError(
            "Expected exact Status, Created by/Authors, Verified by, and Verified hash metadata after H1"
        )
    status, updated = matches[0].groups()  # type: ignore[union-attr]
    creator, created = matches[1].groups()  # type: ignore[union-attr]
    verifier, verified, decision = matches[2].groups()  # type: ignore[union-attr]
    digest = matches[3].group(1)  # type: ignore[union-attr]
    parse_time(updated)
    parse_time(created)
    if verified != "—":
        parse_time(verified)
    if not creator.strip() or creator == "—":
        raise ValueError("Created by / Authors must identify the actual planning agent and model")
    for entry in creator.split(","):
        if not re.fullmatch(r"[^()]+ \([^)]+\)", entry.strip()):
            raise ValueError("Each author must be formatted 'Agent (Model)'")
    if verifier != "—" and not re.fullmatch(r"[^()]+ \([^)]+\)", verifier):
        raise ValueError("Verified by must be formatted 'Agent (Model)' or '—'")
    return dict(
        status=status,
        updated=updated,
        creator=creator,
        created=created,
        verifier=verifier,
        verified=verified,
        decision=decision,
        digest=digest,
    )


def metadata(text: str) -> dict:
    lines = text.splitlines()
    if (
        len(lines) >= 2
        and STATUS.fullmatch(lines[1])
        and len(lines) > 2
        and lines[2].startswith("**Created by:**")
    ):
        result = metadata_legacy(text)
        result.update(
            version=1,
            authors=[x.strip() for x in result["creator"].split(",")],
            implementation_verified_by="—",
            implementation_verified="—",
        )
        return result
    identity = r"[^,()]+ \([^)]+\)"
    ts = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z"
    if len(lines) < 8 or not lines[0].startswith("# ") or lines[1] != "" or lines[7] != "":
        raise ValueError("Unrecognised plan header")
    patterns = [
        rf"\*\*Status:\*\* (stub|draft|ready-for-review|ready|implemented|archived) \| \*\*Updated:\*\* ({ts})",
        rf"\*\*Authors:\*\* ({identity}(?:, {identity})*) \| \*\*Created:\*\* ({ts})",
        rf"\*\*Verified by:\*\* (—|{identity}) \| \*\*Verified:\*\* (—|{ts}) \| \*\*Verification:\*\* (pending|changes-requested|approved)",
        r"\*\*Verified hash:\*\* (—|sha256:[0-9a-f]{64})",
        rf"\*\*Implementation verified by:\*\* (—|{identity}) \| \*\*Implementation verified:\*\* (—|{ts})",
    ]
    matches = [re.fullmatch(p, line) for p, line in zip(patterns, lines[2:7])]
    if any(m is None for m in matches):
        raise ValueError("Unrecognised plan header")
    status, updated = matches[0].groups()
    creator, created = matches[1].groups()
    verifier, verified, decision = matches[2].groups()
    digest = matches[3].group(1)
    impl_by, impl_at = matches[4].groups()
    for value in (updated, created, verified, impl_at):
        if value != "—":
            parse_time(value)
    return dict(
        version=2,
        status=status,
        updated=updated,
        creator=creator,
        authors=creator.split(", "),
        created=created,
        verifier=verifier,
        verified=verified,
        decision=decision,
        digest=digest,
        implementation_verified_by=impl_by,
        implementation_verified=impl_at,
    )


def history_ranges(text: str) -> list[tuple[int, int]]:
    """Return the character ranges of inline history sections, ignoring headings in code."""
    matches = list(SECTION.finditer(literal_mask(text)))
    return [
        (match.start(), matches[i + 1].start() if i + 1 < len(matches) else len(text))
        for i, match in enumerate(matches)
        if match.group(1).strip() in plan_history.HISTORY_SECTIONS
    ]


def unresolved_plan_links(path: Path, text: str) -> list[str]:
    """Relative links in the plan's own sections that closure would refuse.

    Like closure, ignore targets outside the repository. Closure refuses the rest once
    the plan is frozen, so authors fix them before review.
    """
    root = plan_root(path).resolve()
    history = history_ranges(text)
    found = []
    for match in inline_links(text):
        target = text[match.start(2) : match.end(2)]
        if not relative_target(target) or any(
            start <= match.start() < end for start, end in history
        ):
            continue
        resolved = (path.parent / target.partition("#")[0]).resolve()
        if resolved.is_relative_to(root) and not resolved.exists():
            line = text.count("\n", 0, match.start()) + 1
            found.append(f"unresolved link {target} (line {line})")
    return found


def require_resolved_links(path: Path, text: str) -> None:
    found = unresolved_plan_links(path, text)
    if found:
        raise ValueError(
            f"{path}: {'; '.join(found)}; fix the target, or wrap quoted Markdown in "
            "backticks so it stays literal, because closure refuses unresolved links"
        )


def sections(text: str) -> dict[str, str]:
    matches = list(SECTION.finditer(text))
    result: dict[str, str] = {}
    for i, match in enumerate(matches):
        name = match.group(1).strip()
        if name in result:
            raise ValueError(f"Duplicate top-level plan section: {name}")
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        result[name] = text[match.end() : end]
    return result


def _normalize_table_row(stripped: str) -> str:
    cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", stripped.strip("|"))]
    if cells and all(TABLE_SEP_CELL.fullmatch(c) for c in cells):
        norm_cells = []
        for c in cells:
            left = ":" if c.startswith(":") else ""
            right = ":" if c.endswith(":") else ""
            norm_cells.append(f"{left}---{right}")
        return "| " + " | ".join(norm_cells) + " |"
    return "| " + " | ".join(re.sub(r"\s+", " ", c) for c in cells) + " |"


def fingerprint_legacy(text: str) -> str:
    """Hash the reviewed design, excluding metadata, blank lines, and mutable execution records.

    Prettier-safe: normalizes blank lines, table padding, and prose whitespace.
    Progress lines are omitted; checkbox state is normalised.
    """
    mapping = sections(text)
    missing = [name for name in NORMATIVE if name not in mapping]
    if missing:
        raise ValueError("Missing reviewable section(s): " + ", ".join(missing))
    title = re.sub(r"\s+", " ", text.splitlines()[0].strip())
    lines = [title]
    for name in NORMATIVE:
        lines.append(f"## {name}")
        for raw in mapping[name].splitlines():
            stripped = raw.strip()
            if not stripped:
                continue
            if name == "Implementation tasks" and TASK_PROGRESS.fullmatch(stripped):
                continue
            if name in {"Implementation tasks", "Verification and definition of done"}:
                raw_norm = CHECKBOX.sub(r"\1[ ]\2", raw.rstrip())
                stripped = raw_norm.strip()
            if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
                lines.append(_normalize_table_row(stripped))
            else:
                lines.append(re.sub(r"\s+", " ", stripped))
    return "sha256:" + hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def normative_lines(text: str, *, neutral: bool = True) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    mapping = sections(text)
    names = (
        "Goal",
        "Scope",
        "Required reading",
        "Codebase context",
        "Technical decisions",
        "Specification changes",
        "Implementation tasks",
        "Verification and definition of done",
        "Risks and open questions",
    )
    if neutral:
        scans = {name: link_spans(body) for name, body in mapping.items() if name in names}
        definitions = {
            definition
            for spans, _ in scans.values()
            for _, _, _, definition in spans
            if definition is not None
        }
        scans = {
            name: link_spans(body, definitions) for name, body in mapping.items() if name in names
        }
        protected = set().union(*(uses for _, uses in scans.values()))
        for name in names:
            body = mapping.get(name)
            if body is None:
                continue
            for start, end, replacement, definition in reversed(scans[name][0]):
                if definition is None or definition not in protected:
                    body = body[:start] + replacement + body[end:]
            mapping[name] = body
    lines = [re.sub(r"\s+", " ", text.splitlines()[0]).strip()]
    for name in names:
        if name not in mapping:
            if name in {"Required reading", "Specification changes"}:
                continue
            raise ValueError(f"Missing section: ## {name}")
        lines.append(f"## {name}")
        for raw in mapping[name].splitlines():
            if name == "Implementation tasks" and re.match(r"^\s*- \*\*Progress:\*\*", raw):
                continue
            if name in {
                "Implementation tasks",
                "Verification and definition of done",
                "Specification changes",
            }:
                raw = re.sub(r"^(\s*[-*] )\[[xX]\]", r"\1[ ]", raw)
            line = raw.strip()
            if not line:
                continue
            if line.startswith("|") and line.endswith("|"):
                cells = [re.sub(r"\s+", " ", c).strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]]
                if all(re.fullmatch(r":?-+:?", c) for c in cells):
                    cells = [
                        (":" if c.startswith(":") else "")
                        + "---"
                        + (":" if c.endswith(":") else "")
                        for c in cells
                    ]
                lines.append("| " + " | ".join(cells) + " |")
            else:
                lines.append(re.sub(r"\s+", " ", line))
    return lines


def fingerprint_v2_link_targets(text: str) -> str:
    return (
        "sha256:"
        + hashlib.sha256("\n".join(normative_lines(text, neutral=False)).encode()).hexdigest()
    )


def fingerprint(text: str) -> str:
    return "sha256:" + hashlib.sha256("\n".join(normative_lines(text)).encode()).hexdigest()


def stamp_algorithm(text: str, info: dict):
    if info["version"] == 1:
        return fingerprint_legacy
    if info["digest"] != "—" and fingerprint(text) != info["digest"]:
        return fingerprint_v2_link_targets
    return fingerprint


PRODUCT_ALIASES = {
    "claude": "Claude Code",
    "claude-code": "Claude Code",
    "claude code": "Claude Code",
    "antigravity": "Google Antigravity",
    "google antigravity": "Google Antigravity",
    "gemini": "Google Antigravity",
    "codex": "Codex",
    "openai codex": "Codex",
    "chatgpt": "Codex",
}
IDENTITY_FORBIDDEN = re.compile(r"[\r\n,()]")
IDENTITY_PARTS = re.compile(r"^(.*?) \((.*)\)$", re.DOTALL)


def canonical_product(name: str) -> str:
    """Map known product aliases to one spelling; unknown names stay trimmed literals."""
    trimmed = name.strip()
    return PRODUCT_ALIASES.get(re.sub(r"\s+", " ", trimmed).casefold(), trimmed)


def split_identity(identity: str) -> tuple[str, str]:
    """Split a stored 'Product (Model)' identity; a bare product has an empty model."""
    match = IDENTITY_PARTS.fullmatch(identity.strip())
    if match is None:
        return identity.strip(), ""
    return match.group(1).strip(), match.group(2).strip()


def agent_name(identity: str) -> str:
    """Canonical case-folded product of a stored or supplied identity."""
    return canonical_product(split_identity(identity)[0]).casefold()


def identity_key(identity: str) -> tuple[str, str]:
    """Comparison key: canonical product plus case-insensitive model (no fuzzy aliasing)."""
    return agent_name(identity), split_identity(identity)[1].casefold()


def canonical_identity(identity: str) -> str:
    product, model = split_identity(identity)
    product = canonical_product(product)
    return f"{product} ({model})" if model else product


def _identity_part(
    label: str, flag: str | None, variable: str, env: "os._Environ[str] | dict[str, str]"
) -> str:
    if flag is None:
        value = env.get(variable)
        if value is None:
            raise ValueError(f"Agent {label} is required: pass --{label} or set {variable}")
        source = variable
    else:
        value = flag
        source = f"--{label}"
    value = value.strip()
    if not value:
        raise ValueError(f"{source} must not be empty")
    if IDENTITY_FORBIDDEN.search(value):
        raise ValueError(f"{source} must not contain newlines, commas or parentheses")
    return value


def resolve_identity(
    agent_arg: str | None, model_arg: str | None, env: dict[str, str] | None = None
) -> tuple[str, str]:
    """Resolve (canonical product, model); explicit flags beat AGENT_NAME / AGENT_MODEL individually."""
    source = os.environ if env is None else env
    agent = _identity_part("agent", agent_arg, "AGENT_NAME", source)
    model = _identity_part("model", model_arg, "AGENT_MODEL", source)
    return canonical_product(agent), model


def author_agents(creator_field: str) -> set[str]:
    return {agent_name(entry) for entry in creator_field.split(",") if " (" in entry}


def _has_open_blocking_questions(text: str) -> str | None:
    mapping = sections(text)
    risks = mapping.get("Risks and open questions", "")
    open_q = mapping.get("Open Questions", "")
    for line in risks.splitlines():
        m = re.match(r"^\s*-\s*\*\*Blocking:\*\*\s*(.+)$", line)
        if m:
            val = m.group(1).strip()
            if val.lower() not in {"none", "none."}:
                return f"Unresolved blocking question in Risks and open questions: {val}"
    if open_q.strip():
        non_none = [
            l.strip()
            for l in open_q.splitlines()
            if l.strip() and l.strip().lower() not in {"none", "none.", "- none", "- none."}
        ]
        if non_none:
            return f"Unresolved items in ## Open Questions: {non_none[0]}"
    return None


def check(text: str, *, require_ready: bool = False) -> str:
    info = metadata(text)
    if require_ready and info["status"] not in {"ready", "implemented"}:
        raise ValueError(f"Plan status is {info['status']}; implementation requires ready")
    impl_empty = (
        info["implementation_verified_by"] == "—" and info["implementation_verified"] == "—"
    )
    if info["status"] in {"stub", "draft", "ready-for-review"}:
        if (
            info["verifier"] != "—"
            or info["verified"] != "—"
            or info["digest"] != "—"
            or not impl_empty
        ):
            raise ValueError(
                f"{info['status']} has stale verified metadata; invalidate it before re-review"
            )
        if info["decision"] not in {"pending", "changes-requested"}:
            raise ValueError(
                f"{info['status']} must have pending or changes-requested verification"
            )
        if info["status"] == "ready-for-review" and info["decision"] != "pending":
            raise ValueError("ready-for-review requires pending verification")
        if require_ready:
            raise ValueError(f"{info['status']} cannot be implemented")
        return f"{info['status'].upper()} — not eligible for implementation"
    if info["decision"] != "approved":
        raise ValueError(f"Plan is {info['status']} but verification is not approved")
    if info["verifier"] == "—" or info["verified"] == "—" or info["digest"] == "—":
        raise ValueError("Missing reviewer identity or timestamp")
    if info["status"] == "archived":
        if "—" in (info["implementation_verified_by"], info["implementation_verified"]):
            raise ValueError("Missing implementation verification stamp")
        return "ARCHIVED — stamps present"
    if not impl_empty:
        raise ValueError("Unexpected implementation verification stamp")
    actual = stamp_algorithm(text, info)(text)
    if actual != info["digest"]:
        remedy = (
            "return to draft and re-review"
            if info["status"] == "ready"
            else "refer the correction to the maintainer for amendment"
        )
        raise ValueError(
            f"Plan has changed since independent verification (fingerprint mismatch); {remedy}"
        )
    history = sections(text).get("Plan review history")
    if history is None:
        raise ValueError("Plan has no review history")
    rows = [
        re.split(r"(?<!\\)\|", l.strip())[1:-1]
        for l in history.splitlines()
        if l.strip().startswith("|") and l.strip().endswith("|")
    ]
    rows = [[c.strip() for c in row] for row in rows]
    if (
        len(rows) < 3
        or len(rows[-1]) < 3
        or rows[-1][1] != info["verifier"]
        or rows[-1][2] not in {"approved", "migrated"}
    ):
        raise ValueError("No matching approved independent-review record in plan review history")
    check_structure(text)
    return f"VERIFIED {info['status']} — approved by {info['verifier']} at {info['verified']}; fingerprint matches"


def substitute_metadata(
    text: str,
    *,
    status: str | None = None,
    creator: str | None = None,
    reviewer: str | None = None,
    verified: str | None = None,
    decision: str | None = None,
    digest: str | None = None,
) -> str:
    lines = text.splitlines(keepends=True)
    i0, i1, i2, i3 = _metadata_line_indices(lines)
    info = metadata(text)
    creator_label = "Authors" if lines[i1].startswith("**Authors:**") else "Created by"
    lines[i0] = f"**Status:** {status or info['status']} | **Updated:** {stamp()}\n"
    lines[i1] = (
        f"**{creator_label}:** {creator if creator is not None else info['creator']} | "
        f"**Created:** {info['created']}\n"
    )
    lines[i2] = (
        f"**Verified by:** {reviewer if reviewer is not None else info['verifier']} | "
        f"**Verified:** {verified if verified is not None else info['verified']} | "
        f"**Verification:** {decision or info['decision']}\n"
    )
    lines[i3] = f"**Verified hash:** {digest if digest is not None else info['digest']}\n"
    return "".join(lines)


def append_history(text: str, reviewer: str, decision: str, finding: str, when: str) -> str:
    mapping = sections(text)
    if "Plan review history" not in mapping:
        raise ValueError("Missing ## Plan review history — migrate plan template first")
    safe = lambda s: s.replace("|", "\\|").replace("\n", " ").strip()
    line = f"| {when} | {safe(reviewer)} | {safe(decision)} | {safe(finding)} |"
    heading = next(m for m in SECTION.finditer(text) if m.group(1).strip() == "Plan review history")
    header = text[heading.start() : heading.end()]
    prefix, rest = text[: heading.start()], text[heading.end() :]
    next_section = re.search(r"^## ", rest, re.MULTILINE)
    if next_section is None:
        review_body = rest
        suffix = ""
    else:
        review_body = rest[: next_section.start()]
        suffix = rest[next_section.start() :]
    norm_lines = [
        _normalize_table_row(l.strip())
        for l in review_body.splitlines()
        if l.strip().startswith("|") and l.strip().endswith("|")
    ]
    if REVIEW_TABLE_HEADER_NORM not in norm_lines:
        raise ValueError("Missing expected review history table header")
    rows = review_body.splitlines(keepends=True)
    last = max(
        i for i, row in enumerate(rows) if row.strip().startswith("|") and row.strip().endswith("|")
    )
    rows.insert(last + 1, line + "\n")
    out = prefix + header + "".join(rows).rstrip() + "\n"
    if suffix:
        out += "\n" + suffix
    return out


def append_table(text: str, section: str, header: str, cells: list[str]) -> str:
    match = re.search(rf"^## {re.escape(section)}\s*$", text, re.MULTILINE)
    if not match:
        raise ValueError(f"Missing ## {section}")
    end = re.search(r"^## ", text[match.end() :], re.MULTILINE)
    stop = match.end() + end.start() if end else len(text)
    body = text[match.end() : stop]
    rows = body.splitlines(keepends=True)
    normal = lambda row: (
        "| " + " | ".join(c.strip() for c in row.strip().strip("|").split("|")) + " |"
    )
    if not any(normal(row) == header for row in rows if row.strip().startswith("|")):
        raise ValueError(f"Missing expected {section} table header")
    last = max(
        i for i, row in enumerate(rows) if row.strip().startswith("|") and row.strip().endswith("|")
    )
    rows.insert(
        last + 1,
        "| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |\n",
    )
    return text[: match.end()] + "".join(rows) + text[stop:]


def index_change(
    path: Path,
    before: dict,
    after: dict,
    description: str | None = None,
    destination: Path | None = None,
) -> Change | None:
    index = index_path(path)
    if index is None:
        return None
    original = read_bytes(index)
    if original is None:
        raise ValueError(f"Plan index is missing: {index}")
    updated = rewrite(
        original.decode("utf-8"),
        path.relative_to(index.parent).as_posix(),
        before["status"],
        after["status"],
        after["creator"],
        after["verifier"],
        destination=destination.relative_to(index.parent).as_posix() if destination else None,
        description=description,
    )
    return Change(index, original, updated.encode("utf-8"))


def save_transition(
    transaction,
    path: Path,
    original: bytes,
    text: str,
    description: str | None = None,
    *,
    extra: list[Change] | tuple[Change, ...] = (),
    history: plan_history.History | None = None,
) -> None:
    """Commit the plan, any sidecar, any index change and ``extra`` in one operation.

    In sidecar mode ``text`` is the combined text a gate edited and ``history`` is the
    History from ``plan_history.combine``; the plan and sidecar are written together.
    """
    if history is not None and not history.inline:
        changes = plan_history.write_changes(path, original, text, history)
        text = changes[0].after.decode("utf-8")
    else:
        changes = [Change(path, original, text.encode("utf-8"))]
    indexed = index_change(path, metadata(original.decode("utf-8")), metadata(text), description)
    if indexed is not None:
        changes.append(indexed)
    transaction.commit([*changes, *extra])


def check_current_index(path: Path, info: dict) -> None:
    index = index_path(path)
    if index is None:
        return
    original = read_bytes(index)
    if original is None:
        raise ValueError(f"Plan index is missing: {index}")
    _, rows, _ = parse_index(original.decode("utf-8"))
    source = path.relative_to(index.parent).as_posix()
    row = require_row(rows, source, info["status"])
    if row.fields[2:4] != [info["creator"], info["verifier"]]:
        raise ValueError(
            f"Plan index authors or reviewer for {source} do not match the plan metadata"
        )


def transition_command(action: str, path: Path, args: list[tuple[str, str | None]]) -> str:
    argv = ["bun", "run", "plans:review", action, str(path)]
    for flag, value in args:
        if value is not None:
            argv.extend((flag, value))
    return shlex.join(argv)


def migrate(path: Path, agent: str | None, model: str | None, authors: str | None) -> str:
    command = transition_command(
        "migrate", path, [("--agent", agent), ("--model", model), ("--authors", authors)]
    )
    with operation(plan_root(path), command) as transaction:
        if transaction.recovered:
            return f"MIGRATED: {path} (recovered)"
        return migrate_locked(transaction, path, agent, model, authors)


def migrate_locked(
    transaction, path: Path, agent: str | None, model: str | None, authors: str | None
) -> str:
    original = path.read_bytes()
    text, stored = plan_history.combine(path, original.decode("utf-8").replace("\r\n", "\n"))
    info = metadata(text)
    if info["status"] in {"implemented", "archived"}:
        raise ValueError("Cannot migrate implemented or archived plans")
    if info["version"] == 2 and info["status"] != "ready":
        raise ValueError("Already v2")
    legacy_match = False
    if info["status"] == "ready":
        agent, model = resolve_identity(agent, model)
        if info["decision"] != "approved" or "—" in (
            info["verifier"],
            info["verified"],
            info["digest"],
        ):
            raise ValueError("Invalid legacy approval provenance")
        history = sections(text).get("Plan review history", "")
        rows = [
            [c.strip() for c in re.split(r"(?<!\\)\|", row.strip())[1:-1]]
            for row in history.splitlines()
            if row.strip().startswith("|") and row.strip().endswith("|")
        ]
        if len(rows) < 3 or rows[-1][1:3] != [info["verifier"], "approved"]:
            raise ValueError("Invalid legacy approval history")
        if info["version"] == 2 and info["digest"] == fingerprint(text):
            raise ValueError("Already v2")
        legacy_match = (
            info["digest"] == fingerprint_legacy(text)
            or (info["version"] == 2 and info["digest"] == fingerprint_v2_link_targets(text))
        ) or (info["version"] == 2 and info["digest"] == fingerprint_v2_link_targets(text))
    if info["version"] == 1:
        lines = text.splitlines(keepends=True)
        lines.insert(1, "\n")
        lines[3] = lines[3].replace("**Created by:**", "**Authors:**", 1)
        if authors:
            lines[3] = re.sub(
                r"(?<=\*\*Authors:\*\* ).*?(?= \| \*\*Created:\*\*)", lambda _: authors, lines[3]
            )
        lines.insert(6, "**Implementation verified by:** — | **Implementation verified:** —\n")
        text = "".join(lines)
        for name in ("Escalations", "Review fixes"):
            if name not in sections(text):
                match = re.search(
                    r"^## (?:Plan review history|Implementation and verification log|Change log)",
                    text,
                    re.MULTILINE,
                )
                if not match:
                    raise ValueError("Missing insertion point for migration")
                text = text[: match.start()] + f"## {name}\n\nNone.\n\n" + text[match.start() :]
        mapping = sections(text)
        if "Plan review history" in mapping and "Implementation and verification log" in mapping:
            history = "## Plan review history" + mapping["Plan review history"]
            text = text.replace(history, "", 1)
            match = re.search(r"^## Change log", text, re.MULTILINE)
            if not match:
                raise ValueError("Missing Change log")
            text = text[: match.start()] + history.rstrip() + "\n\n" + text[match.start() :]
        log = re.search(
            r"^## Implementation and verification log\s*$([\s\S]*?)(?=^## |\Z)", text, re.MULTILINE
        )
        if log:
            rows = log.group(1).splitlines(keepends=True)
            for i, row in enumerate(rows):
                cells = re.split(r"(?<!\\)\|", row.strip())[1:-1]
                if len(cells) == 3:
                    cells = [c.strip() for c in cells]
                    cell = (
                        "Agent (model)"
                        if cells[0] == "When (UTC)"
                        else "---"
                        if re.fullmatch(r":?-+:?", cells[0])
                        else "—"
                    )
                    rows[i] = "| " + " | ".join(cells[:2] + [cell] + cells[2:]) + " |\n"
            text = text[: log.start(1)] + "".join(rows) + text[log.end(1) :]
    if info["status"] == "ready":
        if legacy_match:
            text = substitute_metadata(text, digest=fingerprint(text))
            text = append_history(
                text,
                info["verifier"],
                "migrated",
                f"Rehashed under fingerprint v2 by {agent} ({model})",
                stamp(),
            )
            check(text, require_ready=True)
        else:
            text = substitute_metadata(
                text, status="draft", reviewer="—", verified="—", decision="pending", digest="—"
            )
            text = append_table(
                text,
                "Change log",
                "| When (UTC) | Change | Reason |",
                [
                    stamp(),
                    "Migration returned plan to draft",
                    "Stored hash matched neither legacy nor v2 fingerprint",
                ],
            )
    else:
        text = substitute_metadata(text)
    save_transition(transaction, path, original, text, history=stored)
    return f"MIGRATED: {path} ({metadata(text)['status']})"


def record(
    path: Path,
    action: str,
    agent: str | None,
    model: str | None,
    finding: str,
    description: str | None = None,
) -> str:
    flag = "--reason" if action == "invalidate" else "--summary"
    arguments = [
        ("--agent", agent),
        ("--model", model),
        (flag, finding or None),
        ("--description", description),
    ]
    command = transition_command(action, path, arguments)
    with operation(plan_root(path), command) as transaction:
        if transaction.recovered:
            return f"{action.upper()}: {path} (recovered)"
        return record_locked(transaction, path, action, agent, model, finding, description)


def record_locked(
    transaction,
    path: Path,
    action: str,
    agent: str | None,
    model: str | None,
    finding: str,
    description: str | None,
) -> str:
    original = path.read_bytes()
    text, history = plan_history.combine(path, original.decode("utf-8").replace("\r\n", "\n"))
    info = metadata(text)
    if info["version"] == 1:
        raise ValueError(f"v1 header; run bun run plans:review migrate {path}")
    identity = ""
    if action in {"submit", "approve", "request-changes"}:
        product, model_name = resolve_identity(agent, model)
        identity = f"{product} ({model_name})"
    if action in {"approve", "request-changes"}:
        if not finding.strip():
            raise ValueError("A concrete --finding or --summary is required")
        literal_evidence("--summary", finding)
    if action == "submit":
        if info["status"] == "ready-for-review":
            check_current_index(path, info)
            return f"NOOP: {path} is already submitted"
        if info["status"] != "draft":
            raise ValueError("Only draft plans may be submitted for review")
        blocking = re.findall(
            r"^\s*- \*\*Blocking:\*\*\s*(.*)$",
            sections(text).get("Risks and open questions", ""),
            re.MULTILINE,
        )
        if blocking != ["None"]:
            raise ValueError("Exactly one Blocking line with value None is required")
        require_resolved_links(path, text)
        new_creator = info["creator"]
        if agent_name(identity) not in author_agents(new_creator):
            new_creator = f"{new_creator}, {identity}"
        text = substitute_metadata(
            text,
            status="ready-for-review",
            creator=new_creator,
            reviewer="—",
            verified="—",
            decision="pending",
            digest="—",
        )
        check(text)
    elif action == "approve":
        if info["status"] == "ready":
            check(text, require_ready=True)
            check_current_index(path, info)
            return f"NOOP: {path} is already approved"
        if info["status"] != "ready-for-review":
            raise ValueError("Only ready-for-review plans may be approved")
        check_structure(text)
        blocking = _has_open_blocking_questions(text)
        if blocking:
            raise ValueError(blocking)
        check(text)
        require_resolved_links(path, text)
        digest = fingerprint(text)
        when = stamp()
        text = substitute_metadata(
            text,
            status="ready",
            reviewer=identity,
            verified=when,
            decision="approved",
            digest=digest,
        )
        text = append_history(text, identity, "approved", finding, when)
        check(text, require_ready=True)
    elif action == "request-changes":
        if info["status"] not in {"draft", "ready-for-review"}:
            raise ValueError("Only draft or ready-for-review plans may receive changes")
        if info["status"] == "draft" and info["decision"] == "changes-requested":
            latest = sections(text).get("Plan review history", "").strip().splitlines()
            recorded = (
                [cell.strip() for cell in re.split(r"(?<!\\)\|", latest[-1])[1:-1]]
                if latest
                else []
            )
            escaped = finding.replace("|", "\\|").replace("\n", " ").strip()
            if recorded[1:] == [identity, "changes-requested", escaped]:
                check_current_index(path, info)
                return f"NOOP: {path} already records these changes"
        when = stamp()
        text = substitute_metadata(
            text,
            status="draft",
            reviewer="—",
            verified="—",
            decision="changes-requested",
            digest="—",
        )
        text = append_history(text, identity, "changes-requested", finding, when)
        check(text)
    elif action == "invalidate":
        if info["status"] in {"stub", "draft"}:
            check_current_index(path, info)
            return f"NOOP: plan is {info['status']}"
        if not finding.strip():
            raise ValueError("--reason is required")
        literal_evidence("--reason", finding)
        if info["status"] in {"implemented", "archived"}:
            raise ValueError(
                "Implemented/archived plans should be superseded by new plans, not reopened silently"
            )
        text = substitute_metadata(
            text,
            status="draft",
            reviewer="—",
            verified="—",
            decision="pending",
            digest="—",
        )
        if "## Change log" not in text:
            raise ValueError("Missing ## Change log")
        text = append_table(
            text,
            "Change log",
            "| When (UTC) | Change | Reason |",
            [stamp(), "Invalidated approval", finding.strip()],
        )
        check(text)
    else:
        raise ValueError(f"Unsupported action {action}")
    save_transition(transaction, path, original, text, description, history=history)
    return f"{action.upper()}: {path} ({metadata(text)['status']})"


def handoff_git(*args: str, allow_missing: bool = False) -> str:
    result = subprocess.run(["git", "--no-optional-locks", *args], capture_output=True, text=True)
    if result.returncode:
        if allow_missing and result.returncode == 1:
            return ""
        raise ValueError(f"git {args[0]}: {result.stderr.strip() or 'command failed'}")
    return result.stdout


def handoff_target(path: Path) -> tuple[str, str]:
    branch = f"plan/{path.stem}"
    tip = handoff_git(
        "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", allow_missing=True
    ).strip()
    if tip:
        return branch, tip
    return "main", handoff_git("rev-parse", "--verify", "refs/heads/main").strip()


def handoff_blob(revision: str, path: Path) -> str:
    entries = handoff_git("ls-tree", "-z", revision, "--", path.as_posix()).rstrip("\0").split("\0")
    if len(entries) != 1 or "\t" not in entries[0]:
        raise ValueError(f"Expected one tracked plan at {revision}:{path}")
    entry, name = entries[0].split("\t", 1)
    mode, kind, oid = entry.split()
    if mode != "100644" or kind != "blob" or name != path.as_posix():
        raise ValueError(f"Expected a regular tracked plan at {revision}:{path}")
    return oid


HANDOFF_INDEX = Path("specification/plans/README.md")


def handoff_index_row(revision: str, path: Path, status: str) -> list[str]:
    handoff_blob(revision, HANDOFF_INDEX)
    _, rows, _ = parse_index(read_revision(revision, HANDOFF_INDEX))
    row = rows.get(path.name)
    if row is None or row.link[2] != path.name:
        raise ValueError(f"Plan index row is missing at {revision}")
    if row.fields[1] != status:
        raise ValueError(f"Plan index status is {row.fields[1]} at {revision}; expected {status}")
    return row.fields


def handoff_dirty(target: str, path: Path) -> None:
    locations = {handoff_git("rev-parse", "--show-toplevel").rstrip("\n")}
    records = handoff_git("worktree", "list", "--porcelain", "-z").split("\0\0")
    for record in records:
        lines = record.split("\0")
        if f"branch refs/heads/{target}" in lines:
            locations.add(lines[0].removeprefix("worktree "))
    for location in sorted(locations):
        status = handoff_git(
            "-C",
            location,
            "status",
            "--porcelain",
            "--",
            str(path),
            str(path.parent / "history" / path.name),
            str(HANDOFF_INDEX),
        )
        if status:
            raise ValueError(f"Dirty plan or index in {location}: {status.strip()}")


def handoff_history(text: str) -> list[list[str]]:
    records = [
        index_cells(line)
        for line in sections(text).get(REVIEW_HEADING.removeprefix("## "), "").splitlines()
        if line.strip().startswith("|")
    ]
    if len(records) < 2 or any(len(row) != 4 for row in records):
        raise ValueError("Missing or malformed plan review history")
    return records[2:]


def check_handoff(
    path: Path, role: str, target: str, start: str, expected: str, landed: str
) -> dict:
    if path.parent != HANDOFF_INDEX.parent or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]*\.md", path.name
    ):
        raise ValueError("Handoff requires a canonical active plan path")
    for label, oid in (("start", start), ("expected blob", expected), ("landed", landed)):
        if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", oid):
            raise ValueError(f"Invalid {label} object ID")
    branch, tip = handoff_target(path)
    if branch != target:
        raise ValueError(f"Target resolution changed to {branch}; expected {target}")
    handoff_dirty(target, path)
    if handoff_blob(start, path) != expected:
        raise ValueError("Starting revision has a different plan blob")
    original = read_revision(start, path)
    previous = metadata(original)
    check(original)
    handoff_index_row(start, path, previous["status"])
    expected_status = "draft" if role == "author" else "ready-for-review"
    if previous["status"] != expected_status or (
        role == "author" and _has_open_blocking_questions(original)
    ):
        raise ValueError(f"Unexpected starting state for {role}")
    handoff_git("merge-base", "--is-ancestor", start, tip)
    sidecar = path.parent / "history" / path.name
    commits = handoff_git(
        "log", "--format=%H", f"{start}..{tip}", "--", str(path), str(sidecar)
    ).splitlines()
    if commits != [landed]:
        raise ValueError("Exactly one plan-touching commit must match the landed receipt")
    parents = handoff_git("log", "-1", "--format=%P", landed).split()
    if len(parents) != 1 or handoff_blob(parents[0], path) != expected:
        raise ValueError("Landed parent does not hold the expected starting plan blob")

    blob = handoff_blob(landed, path)
    current = read_revision(landed, path)
    info = metadata(current)
    status = info["status"]
    if blob != handoff_blob(tip, path) or handoff_index_row(
        landed, path, status
    ) != handoff_index_row(tip, path, status):
        raise ValueError("Plan blob or index changed after landing")
    if plan_history.sidecar_path(path, current) is not None and handoff_blob(
        landed, sidecar
    ) != handoff_blob(tip, sidecar):
        raise ValueError("Plan history sidecar changed after landing")
    check(current, require_ready=status == "ready")
    algorithm = stamp_algorithm(current, info)
    digest = algorithm(current)
    details = {"commit": landed, "tip": tip, "blob": blob, "fingerprint": digest, "status": status}
    if role == "author":
        blocking = _has_open_blocking_questions(current)
        if status == "draft" and blocking:
            details.update(outcome="author-blocked", findings=blocking)
        elif status == "ready-for-review" and not blocking:
            details.update(outcome="author-submitted")
        else:
            raise ValueError(f"Unexpected author outcome: {status}")
    else:
        before, after = handoff_history(original), handoff_history(current)
        if len(after) != len(before) + 1 or after[:-1] != before:
            raise ValueError("Review must append exactly one history row and preserve earlier rows")
        when, reviewer, decision, findings = after[-1]
        parse_time(when)
        if not all(split_identity(reviewer)) or not findings:
            raise ValueError("Missing review identity or findings")
        if algorithm(original) != digest:
            raise ValueError("Review changed the normative fingerprint")
        if (
            status == "ready"
            and decision == "approved"
            and reviewer == info["verifier"]
            and when == info["verified"]
        ):
            details.update(
                outcome="review-approved", reviewer=reviewer, reviewed=when, findings=findings
            )
        elif status == "draft" and decision == "changes-requested" and info["decision"] == decision:
            details.update(
                outcome="review-changes-requested",
                reviewer=reviewer,
                reviewed=when,
                findings=findings,
            )
        else:
            raise ValueError(
                f"Review decision does not match the landed status: {status}, {decision}"
            )
    handoff_dirty(target, path)
    if handoff_target(path) != (target, tip):
        raise ValueError("Target advanced during handoff verification; recheck the receipt")
    return details


def amendment_targets(text: str, path: Path) -> tuple[list[str], list[str]]:
    """Collect supported link destinations and their resolved identities."""
    raw = []
    bodies = [
        body
        for name, body in sections(text).items()
        if name in (*NORMATIVE, "Required reading", "Specification changes")
    ]
    scans = [link_spans(body)[0] for body in bodies]
    definitions = {}
    for body, spans in zip(bodies, scans):
        for start, end, _, definition in spans:
            if definition is not None:
                match = re.match(r"^ {0,3}\[[^\]]+\]:[ \t]*(<[^>]+>|\S+)", body[start:end])
                if match:
                    definitions.setdefault(definition, match.group(1))
    for body in bodies:
        spans, _ = link_spans(body, set(definitions))
        for start, end, label, definition in spans:
            token = body[start:end]
            if definition is not None:
                match = re.match(r"^ {0,3}\[[^\]]+\]:[ \t]*(<[^>]+>|\S+)", token)
                target = match.group(1) if match else None
            else:
                label_end = len(label) + 2
                match = INLINE.match(token, label_end)
                ref = REFERENCE.match(token, label_end) if not match else None
                target = (
                    match.group(1)
                    if match
                    else definitions.get(reference_label((ref[1] or label)))
                    if ref
                    else None
                )
            if target is not None:
                raw.append(target)
    identities = []
    for target in raw:
        value = target[1:-1] if target.startswith("<") and target.endswith(">") else target
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", value) or value.startswith("/"):
            identities.append(value)
        else:
            name, separator, fragment = value.partition("#")
            resolved = str((path.parent / name).resolve()) if name else str(path.resolve())
            identities.append(resolved + (separator + fragment if separator else ""))
    return raw, identities


def amend(path: Path, maintainer: str, reason: str, rev: str | None = None) -> str:
    """Record a maintainer-authorised correction without altering review history."""
    if path.parent != Path("specification/plans") or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]*\.md", path.name
    ):
        raise ValueError("Amendment requires a canonical active plan path")
    for label, value in (("maintainer", maintainer), ("reason", reason)):
        if not value.strip() or re.search(r"[\r\n\x00-\x1f|`\[\]<>\\]", value):
            raise ValueError(f"Invalid {label}: use plain single-line text")
    if re.search(r"[,()]", maintainer):
        raise ValueError("Invalid maintainer: use a single identity")
    base = rev or "HEAD"
    if base.startswith("-"):
        raise ValueError("Invalid amendment base revision")
    command = transition_command(
        "amend", path, [("--maintainer", maintainer), ("--reason", reason), ("--rev", rev)]
    )
    with operation(plan_root(path), command) as transaction:
        if transaction.recovered:
            return f"AMENDED: {path} (recovered)"
        original = path.read_bytes()
        read(path)  # Reject receipts and unsafe lifecycle inputs.
        working, history = plan_history.combine(path, original.decode("utf-8"))
        if handoff_git("diff", "--cached", "--name-only", "-z").strip("\0"):
            raise ValueError("Amendment requires a clean index")
        changed = handoff_git("diff", "--name-only", "-z").strip("\0").split("\0")
        allowed = {path.as_posix(), (path.parent / "history" / path.name).as_posix()}
        if any(name and name not in allowed for name in changed):
            raise ValueError("Amendment requires no other tracked edits")
        handoff_git("rev-parse", "--verify", f"{base}^{{commit}}")
        if handoff_blob(base, path) != handoff_blob("HEAD", path):
            raise ValueError("Amendment base has a different plan blob from HEAD")
        before = read_revision(base, path)
        info, current = metadata(before), metadata(working)
        if info["version"] != 2 or info["status"] not in {"ready", "implemented"}:
            raise ValueError("Amendment requires an indexed active v2 ready or implemented plan")
        check(before, require_ready=True)
        if {k: v for k, v in info.items() if k != "updated"} != {
            k: v for k, v in current.items() if k != "updated"
        }:
            raise ValueError("Amendment cannot change governance metadata")
        check_current_index(path, current)
        base_row = handoff_index_row(base, path, info["status"])
        if base_row[2:4] != [info["creator"], info["verifier"]]:
            raise ValueError("Base index authors or reviewer do not match")
        check_structure(working)
        old_sections, new_sections = sections(before), sections(working)
        if list(old_sections) != list(new_sections):
            raise ValueError("Amendment cannot add, remove or reorder plan sections")
        normative = set(NORMATIVE) | {"Required reading", "Specification changes"}
        if any(
            old_sections.get(name) != new_sections.get(name)
            for name in set(old_sections) | set(new_sections)
            if name not in normative
        ):
            raise ValueError("Amendment cannot alter existing workflow evidence")

        def evidence(text: str):
            mapping = sections(text)
            checkboxes = re.findall(
                r"(?m)^\s*[-*] \[[ xX]\].*$",
                "\n".join(mapping.get(n, "") for n in sorted(normative)),
            )
            return (
                [re.sub(r"\s+", " ", item.strip()) for item in checkboxes],
                re.findall(
                    r"(?m)^\s*- \*\*Progress:\*\*.*$", mapping.get("Implementation tasks", "")
                ),
            )

        if evidence(before) != evidence(working):
            raise ValueError("Amendment cannot alter progress or checkbox evidence")
        old_lines, new_lines = normative_lines(before), normative_lines(working)
        old_targets, old_identity = amendment_targets(before, path)
        new_targets, new_identity = amendment_targets(working, path)
        if old_lines == new_lines and old_identity == new_identity:
            try:
                check(working, require_ready=True)
                return f"NOOP: {path} has no amendment to record"
            except ValueError:
                pass
        diff = list(
            difflib.unified_diff(
                old_lines, new_lines, fromfile="approved", tofile="amended", lineterm=""
            )
        )
        target_diff = list(
            difflib.unified_diff(
                old_targets,
                new_targets,
                fromfile="old link targets",
                tofile="new link targets",
                lineterm="",
            )
        )
        count = sum(
            line.startswith(("+", "-")) and not line.startswith(("+++", "---")) for line in diff
        )
        old_digest, new_digest = info["digest"], fingerprint(working)
        detail = f"{maintainer.strip()}: {reason.strip()}; original reviewer {info['verifier']}; {old_digest} to {new_digest}; {count} changed lines"
        if old_identity != new_identity:

            def safe_target(value: str) -> str:
                value = html.escape(value)
                return (
                    value.replace("\\", "&#92;")
                    .replace("|", "&#124;")
                    .replace("`", "&#96;")
                    .replace("[", "&#91;")
                    .replace("]", "&#93;")
                )

            detail += (
                "; targets "
                + ", ".join(map(safe_target, old_targets))
                + " to "
                + ", ".join(map(safe_target, new_targets))
            )
        updated = substitute_metadata(working, digest=new_digest)
        updated = append_table(
            updated,
            "Change log",
            "| When (UTC) | Change | Reason |",
            [stamp(), "Maintainer amendment", detail],
        )
        check(updated, require_ready=True)
        transaction.commit(plan_history.write_changes(path, original, updated, history))
        return "\n".join([*diff, *target_diff, f"AMENDED: {path}; {old_digest} to {new_digest}"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    for name in (
        "fingerprint",
        "check",
        "submit",
        "approve",
        "request-changes",
        "invalidate",
        "migrate",
    ):
        sub = cmd.add_parser(name)
        sub.add_argument("plan", type=Path)
        if name in ("check", "fingerprint"):
            sub.add_argument(
                "--rev",
                help="Read the plan from this committed revision instead of the working tree",
            )
        if name == "check":
            sub.add_argument("--require-ready", action="store_true")
        if name in ("submit", "approve", "request-changes"):
            sub.add_argument(
                "--agent", help="Agent product name, e.g. Antigravity (default: $AGENT_NAME)"
            )
            sub.add_argument(
                "--model", help="Actual model identity, not guessed (default: $AGENT_MODEL)"
            )
        if name == "submit":
            sub.add_argument("--description", help="Index description for an explicitly new plan")
        if name in ("approve", "request-changes"):
            sub.add_argument("--summary", required=True, help="Review findings/evidence (short)")
        if name == "invalidate":
            sub.add_argument("--reason", required=True)
        if name == "migrate":
            sub.add_argument("--agent", help="Required for ready plans (default: $AGENT_NAME)")
            sub.add_argument("--model", help="Required for ready plans (default: $AGENT_MODEL)")
            sub.add_argument("--authors")
    handoff = cmd.add_parser(
        "check-handoff", help="Verify a completed phase from committed Git objects"
    )
    handoff.add_argument("plan", type=Path)
    handoff.add_argument("--role", choices=("author", "reviewer"), required=True)
    for option in ("target", "start", "expected-blob", "landed"):
        handoff.add_argument("--" + option, required=True)
    amendment = cmd.add_parser("amend", help="Record a maintainer-authorised wording correction")
    amendment.add_argument("plan", type=Path)
    amendment.add_argument("--maintainer", required=True)
    amendment.add_argument("--reason", required=True)
    amendment.add_argument("--rev", help="Committed base with the same plan blob as HEAD")
    args = parser.parse_args()
    try:
        reject_reserved(args.plan)
        if args.command == "check-handoff":
            result = check_handoff(
                args.plan, args.role, args.target, args.start, args.expected_blob, args.landed
            )
            print(json.dumps(result, ensure_ascii=False))
            return 0
        if args.command == "amend":
            print(amend(args.plan, args.maintainer, args.reason, args.rev))
            return 0
        rev = getattr(args, "rev", None)
        if args.command in {"fingerprint", "check"}:
            if rev is None:
                assert_readable(plan_root(args.plan))
            text = read_revision(rev, args.plan) if rev is not None else read(args.plan)
        if args.command == "fingerprint":
            print(fingerprint(text))
        elif args.command == "check":
            try:
                print(check(text, require_ready=args.require_ready))
            except ValueError:
                if not legacy_archive(text, args.plan) or args.require_ready:
                    raise
                print("ARCHIVED — legacy header")
        elif args.command == "migrate":
            print(migrate(args.plan, args.agent, args.model, args.authors))
        else:
            print(
                record(
                    args.plan,
                    args.command,
                    getattr(args, "agent", None),
                    getattr(args, "model", None),
                    getattr(args, "summary", getattr(args, "reason", "")),
                    getattr(args, "description", None),
                )
            )
        return 0
    except (ValueError, OSError, UnicodeError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
