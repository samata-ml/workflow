"""Resolve plan history held inline or in a sidecar file, without writing.

A plan keeps its execution log, review history and change log either inline
(legacy) or in ``history/<slug>.md`` beside it. A pointer line on line 9 of the
plan marks the sidecar. Every writer receives ``Change`` objects from here and
commits them in one ``Operation.commit`` together with its other files.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re

from plan_operations import Change, is_history_path, read_bytes

HISTORY_SECTIONS = (
    "Implementation and verification log",
    "Plan review history",
    "Change log",
)
TABLE_HEADERS = {
    "Implementation and verification log": "| When (UTC) | Task | Agent (model) | Outcome / commands / evidence |",
    "Plan review history": "| Reviewed (UTC) | Agent (model) | Decision | Findings |",
    "Change log": "| When (UTC) | Change | Reason |",
}
POINTER_PREFIX = "**History:**"
POINTER_LINE = 8
HEADING = re.compile(r"^## (.+?)\s*$", re.MULTILINE)


LOG_HEADING = re.compile(r"^## Implementation and verification log\s*$", re.MULTILINE)


@dataclass(frozen=True)
class History:
    path: Path | None
    text: str
    inline: bool
    before: bytes | None = None
    head: str = ""
    separator: str = ""


def pointer(stem: str) -> str:
    return f"{POINTER_PREFIX} [history/{stem}.md](history/{stem}.md)"


def sidecar_path(plan_path: Path, text: str) -> Path | None:
    """Return the sidecar path, or None for a legacy inline plan.

    Only lines that start with ``**History:**`` count as pointers. The pointer
    must sit on line 9 and be followed by a blank line.
    """
    lines = text.splitlines()
    found = [i for i, line in enumerate(lines) if line.startswith(POINTER_PREFIX)]
    if not found:
        return None
    expected = pointer(plan_path.stem)
    if found != [POINTER_LINE]:
        raise ValueError(f"History pointer must appear once, on line {POINTER_LINE + 1}")
    if lines[POINTER_LINE] != expected:
        raise ValueError(f"Malformed history pointer; expected: {expected}")
    if len(lines) <= POINTER_LINE + 1 or lines[POINTER_LINE + 1] != "":
        raise ValueError("History pointer must be followed by a blank line")
    return plan_path.parent / "history" / f"{plan_path.stem}.md"


def load(plan_path: Path, text: str, sidecar_text: str | None = None) -> History:
    """Resolve the history. ``sidecar_text`` supplies committed content (for example from Git)."""
    sidecar = sidecar_path(plan_path, text)
    if sidecar is None:
        return History(None, text, True)
    if sidecar_text is not None:
        raw = sidecar_text.encode("utf-8")
    else:
        raw = read_bytes(sidecar)
    if raw is None:
        raise ValueError(f"Plan history sidecar is missing: {sidecar}")
    decoded = raw.decode("utf-8")
    first = LOG_HEADING.search(decoded)
    return History(sidecar, decoded, False, raw, decoded[: first.start()] if first else decoded)


def combine(plan_path: Path, text: str, sidecar_text: str | None = None) -> tuple[str, History]:
    """The text a gate analyses: the plan with its history sections appended in inline order.

    Inline plans return unchanged. ``split`` is the exact inverse, so gates keep their
    existing section logic and only the write step differs.
    """
    history = load(plan_path, text, sidecar_text)
    if history.inline:
        return text, history
    first = LOG_HEADING.search(history.text)
    if first is None:
        raise ValueError(
            f"History sidecar has no ## Implementation and verification log: {history.path}"
        )
    separator = "" if text.endswith("\n\n") else "\n" if text.endswith("\n") else "\n\n"
    return text + separator + history.text[first.start() :], replace(history, separator=separator)


def split(plan_path: Path, combined: str, history: History) -> tuple[str, History]:
    """Split gate-edited combined text back into plan text and an updated History."""
    if history.inline:
        return combined, history
    matches = list(LOG_HEADING.finditer(combined))
    if not matches:
        raise ValueError("History sections were removed from the combined plan text")
    cut = matches[-1].start()
    plan_text = combined[:cut]
    if history.separator and plan_text.endswith(history.separator):
        plan_text = plan_text[: -len(history.separator)]
    return plan_text, replace(history, text=history.head + combined[cut:])


def section(history: History, name: str) -> str:
    matches = list(HEADING.finditer(history.text))
    for index, match in enumerate(matches):
        if match.group(1) == name:
            end = matches[index + 1].start() if index + 1 < len(matches) else len(history.text)
            return history.text[match.end() : end]
    raise ValueError(f"Missing ## {name}")


def append_row(history_text: str, section_name: str, header: str, cells: list[str]) -> str:
    import review_gate  # lazy: review_gate imports this module's callers

    return review_gate.append_table(history_text, section_name, header, cells)


def changes(
    plan_path: Path, plan_before: bytes, plan_after: bytes, history: History
) -> list[Change]:
    """The plan change, plus the sidecar change in sidecar mode. Nothing is written."""
    result = [Change(plan_path, plan_before, plan_after)]
    if not history.inline and history.path is not None:
        after = history.text.encode("utf-8")
        if after != history.before:
            result.append(Change(history.path, history.before, after))
    return result


def write_changes(
    plan_path: Path, original: bytes, combined_after: str, history: History
) -> list[Change]:
    """Changes for a gate that edited the combined text: the plan, plus the sidecar when needed."""
    plan_text, updated = split(plan_path, combined_after, history)
    return changes(plan_path, original, plan_text.encode("utf-8"), updated)


def _normal_rows(text: str) -> set[str]:
    return {
        "| " + " | ".join(c.strip() for c in row.strip().strip("|").split("|")) + " |"
        for row in text.splitlines()
        if row.strip().startswith("|")
    }


def sidecar_errors(plan_path: Path, plan_text: str, history: History) -> list[str]:
    """Validate a sidecar plan pair. Legacy inline plans are validated elsewhere."""
    errors = []
    stem = plan_path.stem
    for name in HISTORY_SECTIONS:
        if re.search(rf"^## {re.escape(name)}\s*$", plan_text, re.MULTILINE):
            errors.append(f"Plan holds ## {name}; it belongs in the history sidecar")
    lines = history.text.splitlines()
    if not lines or not lines[0].startswith("# History: "):
        errors.append("History sidecar must start with '# History: <plan title>'")
    if len(lines) < 3 or lines[2] != f"**Plan:** [../{stem}.md](../{stem}.md)":
        errors.append(f"History sidecar back-link must be '**Plan:** [../{stem}.md](../{stem}.md)'")
    elif history.path is not None and (history.path.parent.parent / f"{stem}.md").resolve() != (
        plan_path.resolve()
    ):
        errors.append("History sidecar back-link does not resolve to the plan")
    found = [match.group(1) for match in HEADING.finditer(history.text)]
    if found != list(HISTORY_SECTIONS):
        errors.append(
            "History sidecar must contain exactly these sections in order: "
            + ", ".join(HISTORY_SECTIONS)
        )
    else:
        for name in HISTORY_SECTIONS:
            if TABLE_HEADERS[name] not in _normal_rows(section(history, name)):
                errors.append(f"History sidecar ## {name} is missing its table header")
    return errors
