"""Pure parsing of task identities and path scopes shared by the plan gates."""

import re


TASK_HEADING = re.compile(r"^### (T\d+) [—-] (.+)$", re.MULTILINE)
GLOB_CHARS = "*?["
BACKTICKED = re.compile(r"`([^`]+)`")
REVIEW_ITEM = re.compile(r"^- \[([ xX])\] \*\*(R[1-9]\d*)\*\* (.+)$", re.MULTILINE)
ESCALATION_ITEM = re.compile(
    r"^- \[([ xX])\] \*\*(E[1-9]\d*) \(((?:T|R)[1-9]\d*)\):\*\* \S.*$", re.MULTILINE
)


def check_entry(entry: str) -> str:
    """Validate one repository-relative path or glob entry (no tilde/variable expansion)."""
    entry = entry.strip()
    if not entry:
        raise ValueError("Empty path entry in scope field")
    if entry.startswith("/") or re.match(r"^[A-Za-z]:[\\\\/]", entry):
        raise ValueError(f"Absolute path not allowed in scope field: {entry}")
    if entry.startswith("~") or any(char in entry for char in ("$", "`", "\\", "\x00")):
        raise ValueError(f"Unsupported syntax in scope field: {entry}")
    if ".." in entry.split("/"):
        raise ValueError(f"'..' component not allowed in scope field: {entry}")
    return entry


def parse_path_field(raw: str, label: str) -> list[str]:
    """Parse `None` or comma-separated backticked paths/globs, optionally followed by '— prose'."""
    value = raw.strip()
    if re.fullmatch(r"None(?:\s+—.*)?", value):
        return []
    entries: list[str] = []
    pos = 0
    while True:
        match = BACKTICKED.match(value, pos)
        if match is None:
            raise ValueError(
                f"{label} is ambiguous; expected `None` or backticked paths/globs: {raw.strip()}"
            )
        entries.append(check_entry(match.group(1)))
        pos = match.end()
        comma = re.match(r"\s*,\s*", value[pos:])
        if comma:
            pos += comma.end()
            continue
        if re.fullmatch(r"\s*(?:—.*)?", value[pos:], re.DOTALL):
            return entries
        raise ValueError(
            f"{label} is ambiguous; expected `None` or backticked paths/globs: {raw.strip()}"
        )


def section_span(text: str, name: str) -> tuple[int, int]:
    heading = re.search(rf"^## {re.escape(name)}\s*$", text, re.MULTILINE)
    if heading is None:
        raise ValueError(f"Missing section: ## {name}")
    following = re.search(r"^## ", text[heading.end() :], re.MULTILINE)
    return heading.end(), heading.end() + following.start() if following else len(text)


def task_blocks(text: str) -> dict[str, tuple[int, int]]:
    """Absolute (start, end) offsets of each task block inside ## Implementation tasks."""
    start, end = section_span(text, "Implementation tasks")
    body = text[start:end]
    heads = list(TASK_HEADING.finditer(body))
    return {
        m.group(1): (
            start + m.start(),
            start + (heads[i + 1].start() if i + 1 < len(heads) else len(body)),
        )
        for i, m in enumerate(heads)
    }


def field_line(block: str, name: str, tid: str) -> str:
    matches = re.findall(rf"^- \*\*{re.escape(name)}:\*\*[ \t]*(.*)$", block, re.MULTILINE)
    if len(matches) > 1:
        raise ValueError(f"{tid} has duplicate '**{name}:**' fields")
    if not matches:
        raise ValueError(f"{tid} is missing '**{name}:**'")
    return matches[0]


def brief_requirements(text: str):
    """Parse opt-in applicability declarations and validate their task associations."""
    try:
        start, end = section_span(text, "Technical decisions")
    except ValueError:
        return None
    section = text[start:end]
    markers = list(re.finditer(r"^### Task brief requirements\s*$", section, re.M))
    if not markers:
        if re.search(r"^- \*\*Requirements:\*\*", text, re.M):
            raise ValueError(
                "Task requirement references need Task brief requirements declarations"
            )
        return None
    if len(markers) != 1:
        raise ValueError("Duplicate Task brief requirements sections")
    body = section[markers[0].end() :]
    next_heading = re.search(r"^#{1,3} ", body, re.M)
    if next_heading:
        body = body[: next_heading.start()]
    pattern = re.compile(
        r"^- \*\*([A-Za-z][A-Za-z0-9_-]*):\*\* \*\*Applies:\*\* (all|T[1-9]\d*(?:, T[1-9]\d*)*) \| \*\*Source:\*\* (`[^`]+`(?:, `[^`]+`)*) — (\S.*)$"
    )
    declarations = {}
    blocks = task_blocks(text)
    for line in body.splitlines():
        if not line.strip():
            continue
        match = pattern.fullmatch(line)
        if not match:
            raise ValueError(f"Malformed task brief requirement: {line}")
        rid, applies, locator, _ = match.groups()
        if rid in declarations:
            raise ValueError(f"Duplicate task brief requirement {rid}")
        for location in BACKTICKED.findall(locator):
            if not re.fullmatch(r"[^#:\s]+(?:#[A-Za-z0-9_-]+|:[1-9]\d*)", location):
                raise ValueError(f"{rid} requires an exact local source locator")
            check_entry(location.split("#", 1)[0].split(":", 1)[0])
        tasks = set(blocks) if applies == "all" else set(applies.split(", "))
        if applies != "all" and len(tasks) != len(applies.split(", ")):
            raise ValueError(f"{rid} has duplicate task associations")
        if not tasks or not tasks.issubset(blocks):
            raise ValueError(f"{rid} references unknown tasks")
        declarations[rid] = (tasks, applies == "all", line)
    if not declarations:
        raise ValueError("Task brief requirements must not be empty")
    for tid, (begin, finish) in blocks.items():
        raw = field_line(text[begin:finish], "Requirements", tid).strip()
        refs = [] if raw == "None" else [value.strip() for value in raw.split(",")]
        if len(refs) != len(set(refs)) or any(
            not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", ref) for ref in refs
        ):
            raise ValueError(f"{tid} has malformed or duplicate requirement references")
        for ref in refs:
            if ref not in declarations or tid not in declarations[ref][0]:
                raise ValueError(f"{tid} references unknown or inapplicable requirement {ref}")
        for rid, (tasks, global_requirement, _) in declarations.items():
            if not global_requirement and tid in tasks and rid not in refs:
                raise ValueError(f"{tid} is missing applicable requirement {rid}")
    return declarations


def scope_rules(text: str, tid: str) -> tuple[list[str], list[str]]:
    """Return (likely, deny) entries for a T or R item; deny includes any plan-wide Must-not-touch."""
    start, end = section_span(text, "Scope")
    plan_wide = re.findall(r"^\*\*Must not touch:\*\*[ \t]*(.*)$", text[start:end], re.MULTILINE)
    if len(plan_wide) > 1:
        raise ValueError("Duplicate plan-wide '**Must not touch:**' fields in Scope")
    deny = parse_path_field(plan_wide[0], "Scope Must not touch") if plan_wide else []
    if tid.startswith("R"):
        start, end = section_span(text, "Review fixes")
        body = text[start:end]
        item = re.search(
            rf"^- \[[ xX]\] \*\*{re.escape(tid)}\*\* `([^`]+)` `([^`]+)`", body, re.MULTILINE
        )
        if item is None:
            raise ValueError(
                f"{tid} must start with a backticked target path and a backticked symbol"
            )
        target, symbol = check_entry(item.group(1)), item.group(2).strip()
        if any(char in target for char in GLOB_CHARS):
            raise ValueError(f"{tid} target must be an exact path, not a glob: {target}")
        if "/" in symbol or any(char in symbol for char in GLOB_CHARS):
            raise ValueError(f"{tid} second token must be a symbol, not a path or glob: {symbol}")
        return [target], deny
    blocks = task_blocks(text)
    if tid not in blocks:
        raise ValueError(f"Unknown task {tid}")
    block = text[blocks[tid][0] : blocks[tid][1]]
    likely = parse_path_field(field_line(block, "Likely files", tid), f"{tid} Likely files")
    deny = (
        parse_path_field(field_line(block, "Must not touch", tid), f"{tid} Must not touch") + deny
    )
    return likely, deny


def structure_errors(text: str) -> list[str]:
    """Report duplicate IDs, invalid escalation references and scope grammar."""
    errors: list[str] = []
    identified: dict[str, int] = {}
    escalations = []
    scopes = []
    for name, pattern, id_group in (
        ("Implementation tasks", TASK_HEADING, 1),
        ("Review fixes", REVIEW_ITEM, 2),
        ("Escalations", ESCALATION_ITEM, 2),
    ):
        try:
            start, end = section_span(text, name)
        except ValueError:
            continue  # Section presence is checked by the plan validator.
        body = text[start:end]
        if name == "Implementation tasks" and not pattern.search(body):
            errors.append(
                "No tasks formatted as '### T1 — <Title>' found under Implementation tasks."
            )
        if name == "Escalations":
            for offset, line_text in enumerate(body.splitlines(), text.count("\n", 0, start) + 1):
                if (
                    line_text.strip()
                    and line_text.strip() != "None."
                    and not pattern.fullmatch(line_text)
                ):
                    errors.append(f"Malformed Escalations item at line {offset}")
        for match in pattern.finditer(body):
            item_id = match[id_group]
            line = text.count("\n", 0, start + match.start()) + 1
            if item_id in identified:
                errors.append(f"Duplicate {item_id} at lines {identified[item_id]} and {line}")
                continue
            identified[item_id] = line
            if name == "Escalations":
                escalations.append((item_id, match[3], line))
            else:
                scopes.append((item_id, line))

    for item_id, subject, line in escalations:
        if subject not in identified:
            errors.append(f"{item_id} at line {line} references unknown item {subject}")
    for item_id, line in scopes:
        try:
            scope_rules(text, item_id)
        except ValueError as exc:
            errors.append(f"{exc} (line {line})")
    try:
        brief_requirements(text)
    except ValueError as exc:
        errors.append(str(exc))
    return errors


def check_structure(text: str) -> None:
    errors = structure_errors(text)
    if errors:
        raise ValueError("\n".join(errors))
