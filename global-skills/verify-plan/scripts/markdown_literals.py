"""Guard Markdown code for plan review and record projection."""

import re

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\r?\n")
QUOTE_PREFIX = re.compile(r"^(?: {0,3}>[ \t]?)*")


def literal_mask(text: str) -> str:
    """Mask block and inline code without changing character positions."""
    masked = list(text)
    block = bytearray(len(text))

    def hide(start: int, end: int) -> None:
        for index in range(start, end):
            if text[index] != "\n":
                masked[index] = " "

    fence = None
    quote = None
    fence_list = ()
    block_start = True
    indented = False
    offset = 0
    previous_quote = 0
    previous_blank = True
    previous_heading = False
    list_indents = []
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        if fence:
            # Only the containers that opened the fence determine membership.
            # Everything after those prefixes is literal, even another > or list marker.
            rest = content
            for _ in range(quote):
                owner = re.match(r"^ {0,3}>[ \t]?", rest)
                if not owner:
                    break
                rest = rest[owner.end() :]
            else:
                prefix_columns = len(content[: len(content) - len(rest)].expandtabs(4))
                rest = (" " * prefix_columns + rest).expandtabs(4)[prefix_columns:]
                base = fence_list[-1] if fence_list else 0
                spaces = len(rest) - len(rest.lstrip(" "))
                if not rest.strip() or spaces >= base:
                    inner = rest[base:] if rest.strip() else ""
                    match = FENCE.match(inner)
                    hide(offset, offset + len(line))
                    block[offset : offset + len(line)] = b"\1" * len(line)
                    if (
                        match
                        and match[1][0] == fence[0]
                        and len(match[1]) >= len(fence)
                        and not match[2].strip()
                    ):
                        fence = None
                        block_start = True
                    offset += len(line)
                    continue
            fence = None
            block_start = True
        prefix = QUOTE_PREFIX.match(content).group()
        prefix_columns = len(prefix.expandtabs(4))
        inner = (" " * prefix_columns + content[len(prefix) :]).expandtabs(4)[prefix_columns:]
        blank = not inner.strip()
        depth = prefix.count(">")
        if depth != previous_quote:
            list_indents.clear()
        if not blank:
            spaces = len(inner) - len(inner.lstrip(" "))
            while list_indents and spaces < list_indents[-1]:
                list_indents.pop()
            base = list_indents[-1] if list_indents else 0
            inner = inner[base:]
            thematic = bool(
                re.match(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$", inner)
            )
            setext = not block_start and bool(re.match(r"^ {0,3}(?:=+|-+)[ \t]*$", inner))
            item = (
                None
                if thematic or setext
                else re.match(r"^ {0,3}(?:[-+*]|[0-9]{1,9}[.)])( +|$)", inner)
            )
            if item:
                padding = len(item[1])
                end = item.end() - padding + (1 if padding > 4 else padding)
                list_indents.append(base + end)
                inner = inner[end:]
        else:
            item = None
            thematic = False
            setext = False
        match = FENCE.match(inner)
        heading = thematic or bool(re.match(r"^ {0,3}#{1,6}(?:[ \t]|$)", inner)) or setext
        boundary = (
            depth > previous_quote
            or previous_blank
            or blank
            or heading
            or previous_heading
            or item
            or (depth < previous_quote and bool(match))
        )
        if boundary and offset:
            block[offset - 1] = 1
            masked[offset - 1] = "\0"
            block_start = True
            indented = False
        previous_quote, previous_blank, previous_heading = depth, blank, heading
        if match and (match[1][0] != "`" or "`" not in match[2]):
            fence = match[1]
            quote = prefix.count(">")
            fence_list = tuple(list_indents)
            hide(offset, offset + len(line))
            block[offset : offset + len(line)] = b"\1" * len(line)
            indented = False
        elif (indented or block_start) and (inner.startswith("    ") or inner.startswith("\t")):
            hide(offset, offset + len(line))
            block[offset : offset + len(line)] = b"\1" * len(line)
            indented = True
        elif blank:
            block_start = True
        else:
            block_start = False
            indented = False
        offset += len(line)

    index = 0
    while index < len(text):
        if masked[index] != "`":
            index += 1
            continue
        end = index + 1
        while end < len(text) and masked[end] == "`":
            end += 1
        backslashes = 0
        while index > backslashes and text[index - backslashes - 1] == "\\":
            backslashes += 1
        if backslashes % 2:
            index += 1
            continue
        length = end - index
        search = end
        while search < len(text):
            if block[search] or (masked[search] == "\n" and PARAGRAPH_BREAK.match(text, search)):
                break
            if masked[search] != "`":
                search += 1
                continue
            finish = search + 1
            while finish < len(text) and masked[finish] == "`":
                finish += 1
            if finish - search == length:
                hide(index, finish)
                end = finish
                break
            search = finish
        index = end
    return "".join(masked)


# Inline links and images that record projection and closure resolve.
LINK = re.compile(
    r'(!?\[(?:(?!\r?\n[ \t]*\r?\n)[^\[\]\x00])*\]\()([^\s)\x00]+)(\s+"[^"\x00]*")?(\))'
)


def inline_links(text: str):
    """Yield unescaped ``LINK`` matches outside code, with positions in ``text``.

    Matches run over the literal mask, so read groups from ``text`` by span.
    """
    masked = literal_mask(text)
    for match in LINK.finditer(masked):
        opening = match.start() + (1 if masked[match.start()] == "!" else 0)
        escapes = 0
        while opening > escapes and text[opening - escapes - 1] == "\\":
            escapes += 1
        if not escapes % 2:
            yield match


def relative_target(target: str) -> bool:
    """Whether a link target names a file relative to the linking document."""
    return not (re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target) or target.startswith(("#", "/")))


def literal_evidence(label: str, text: str) -> None:
    """Refuse relative Markdown links in text a gate records as workflow evidence.

    History rows cannot be amended, and closure resolves every relative link when it
    moves a plan into archive/, so quoted link syntax must stay inside code spans.
    """
    found = [
        text[match.start() : match.end()]
        for match in inline_links(text)
        if relative_target(text[match.start(2) : match.end(2)])
    ]
    if found:
        raise ValueError(
            f"{label} contains Markdown link syntax outside code spans: {', '.join(found)}; "
            "recorded evidence cannot be amended and closure resolves its links, "
            "so wrap quoted Markdown in backticks"
        )


# Limit neutralisation to complete simple constructs; nested labels and escaped
# delimiters stay subject to ordinary review. Match against the mask but splice
# the original bytes, including inline code in visible labels.
LABEL = r"[^\[\]\n\x00]*"
INLINE = re.compile(r'\(([^\s()<>\x00]+|<[^<>\n\x00]+>)(?:[ \t]+(?:"[^"\n]*"|\'[^\'\n]*\'))?\)')
DEFINITION = re.compile(
    r'(?m)^ {0,3}\[([^\[\]\n\x00]+)\]:[ \t]*(?:<[^<>\n\x00]+>|[^\s\x00]+)(?:[ \t]+(?:"[^"\n]*"|\'[^\'\n]*\'))?[ \t]*(?=$|\x00)'
)
REFERENCE = re.compile(r"\[(" + LABEL + r")\]")


def reference_label(label: str) -> str:
    """Normalise Markdown reference labels for definition matching."""
    return " ".join(label.split()).casefold()


def link_spans(text: str, known_definitions=None):
    """Return removable spans and definition uses that must remain literal."""
    masked = literal_mask(text)
    # Paragraph boundaries are masked newlines. Keep line positions and anchors.
    masked = "".join("\n" if original == "\n" else char for char, original in zip(masked, text))
    definitions = {match.start(): match for match in DEFINITION.finditer(masked)}
    if known_definitions is None:
        known_definitions = {reference_label(match[1]) for match in definitions.values()}
    spans = []
    protected = set()
    pos = 0
    while pos < len(text):
        if pos in definitions:
            definition = definitions[pos]
            spans.append((pos, definition.end(), "", reference_label(definition[1])))
            pos = definition.end()
            continue
        if masked[pos] != "[":
            pos += 1
            continue
        start = pos
        depth = 1
        nested = False
        pos += 1
        while pos < len(text) and depth and masked[pos] != "\n":
            if masked[pos] == "[":
                nested = True
                depth += 1
            elif masked[pos] == "]":
                depth -= 1
            pos += 1
        if depth:
            continue
        label = text[start + 1 : pos - 1]
        inline = INLINE.match(masked, pos)
        ref = REFERENCE.match(masked, pos)
        end = (inline or ref).end() if inline or ref else pos
        escaped = (len(text[:start]) - len(text[:start].rstrip("\\"))) % 2
        image = start > 0 and masked[start - 1] == "!"
        reference = reference_label((ref[1] if ref else "") or label)
        if (
            image
            or nested
            or escaped
            or (not inline and (not ref or reference not in known_definitions))
        ):
            if not inline:
                protected.add(reference)
        else:
            spans.append((start, end, label, None))
        pos = end
    return spans, protected
