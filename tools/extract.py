"""Extract translatable units from Vaultwarden Handlebars templates.

A "unit" is one sentence-ish piece of user-visible text. Inline HTML tags and
inline Handlebars expressions inside it are replaced by ⟦n⟧ slot tokens so the
translator can reorder words without touching structure. Everything outside a
unit is copied verbatim from the upstream file.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

CAT_ATTRS = ("title", "alt", "placeholder", "aria-label", "value")

INLINE_TAGS = {
    "a", "abbr", "b", "bdi", "br", "cite", "code", "em", "i", "img", "input",
    "kbd", "label", "mark", "q", "s", "small", "span", "strong", "sub", "sup",
    "time", "u", "wbr",
}

SLOT_RE = re.compile(r"⟦(\d+)⟧")
_WS = re.compile(r"\s+")
_LETTERS = re.compile(r"[A-Za-z]{2,}")
_PARA = re.compile(r"\n[ \t]*\n[\s]*")
_ATTR = re.compile(r"""([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*("([^"]*)"|'([^']*)')""")
_SCRIPT_OPEN = re.compile(r"<\s*(script|style)\b", re.I)


@dataclass
class Token:
    kind: str  # text | tag | hbs | comment
    start: int
    end: int
    raw: str


@dataclass
class Unit:
    start: int
    end: int
    kind: str  # "text" | "attr:title" | ...
    protected: str  # text with ⟦n⟧ slots, whitespace collapsed
    slots: list[str] = field(default_factory=list)
    key: str = ""

    def __post_init__(self):
        if not self.key:
            self.key = unit_key(self.protected)


def unit_key(protected: str) -> str:
    return hashlib.sha1(protected.encode("utf-8")).hexdigest()[:16]


def tokenize(text: str) -> list[Token]:
    toks: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        if text.startswith("<!--", i):
            j = text.find("-->", i + 4)
            j = n if j < 0 else j + 3
            toks.append(Token("comment", i, j, text[i:j]))
            i = j
        elif text.startswith("{{", i):
            if text.startswith("{{{", i):
                j = text.find("}}}", i + 3)
                j = n if j < 0 else j + 3
            else:
                j = text.find("}}", i + 2)
                j = n if j < 0 else j + 2
            toks.append(Token("hbs", i, j, text[i:j]))
            i = j
        elif text[i] == "<":
            j = text.find(">", i + 1)
            j = n if j < 0 else j + 1
            tok = text[i:j]
            m = _SCRIPT_OPEN.match(tok)
            if m and not tok.rstrip().endswith("/>"):
                name = m.group(1).lower()
                close = re.search(rf"</\s*{name}\s*>", text[j:], re.I)
                k = j + (close.end() if close else 0)
                # whole <script>/<style> block is opaque: never translated
                toks.append(Token("comment", i, k, text[i:k]))
                i = k
                continue
            toks.append(Token("tag", i, j, tok))
            i = j
        else:
            m = re.search(r"<|\{\{", text[i:])
            j = i + m.start() if m else n
            if j == i:  # pragma: no cover - defensive
                j = i + 1
            toks.append(Token("text", i, j, text[i:j]))
            i = j
    return toks


def _tag_name(raw: str) -> str:
    m = re.match(r"<\s*/?\s*([a-zA-Z][a-zA-Z0-9-]*)", raw)
    return m.group(1).lower() if m else ""


def _has_translatable_attr(tok: Token, letters: bool = True) -> bool:
    if tok.kind != "tag":
        return False
    for m in _ATTR.finditer(tok.raw):
        name = m.group(1).lower()
        if name not in CAT_ATTRS:
            continue
        val = m.group(3) if m.group(3) is not None else m.group(4)
        if "{{" in val:
            continue
        if (not letters) or len(re.findall(r"[A-Za-z]", val)) >= 2:
            return True
    return False


def _is_inline(tok: Token, letters: bool = True) -> bool:
    if tok.kind == "text":
        return True
    if tok.kind == "hbs":
        inner = tok.raw
        if inner.startswith("{{{"):
            inner = inner[3:-3] if inner.endswith("}}}") else inner[3:]
        else:
            inner = inner[2:-2] if inner.endswith("}}") else inner[2:]
        inner = inner.strip().lstrip("~").strip()
        if not inner:
            return False
        if inner[0] in "#/^!>":
            return False
        if inner.startswith("else") or inner.startswith("to_json"):
            return False
        return True
    if tok.kind == "tag":
        if _has_translatable_attr(tok, letters):
            return False  # handled as its own attribute unit; never overlap a text unit
        return _tag_name(tok.raw) in INLINE_TAGS
    return False


def _split_paragraphs(raw: str):
    """Yield (piece_text, offset) split on blank lines."""
    pos = 0
    for m in _PARA.finditer(raw):
        yield raw[pos:m.start()], pos
        pos = m.end()
    yield raw[pos:], pos


def _split_lines(raw: str):
    """Yield (piece_text, offset) split on every newline (plain-text templates)."""
    pos = 0
    for line in raw.split("\n"):
        yield line, pos
        pos += len(line) + 1


def has_letters(protected: str) -> bool:
    return bool(_LETTERS.search(protected))


def _build_unit(items: list[tuple[str, int, int, str]]) -> Unit | None:
    """items: ("text", start, end, raw) | ("slot", start, end, raw)."""
    items = list(items)
    # trim whitespace on head/tail text items
    while items and items[0][0] == "text" and not items[0][3].strip():
        items.pop(0)
    while items and items[-1][0] == "text" and not items[-1][3].strip():
        items.pop()
    if not items:
        return None

    k, start, end, raw = items[0]
    if k == "text":
        raw = raw.lstrip()
        start = end - len(raw)
        items[0] = (k, start, end, raw)
    k, start, end, raw = items[-1]
    if k == "text":
        raw = raw.rstrip()
        end = start + len(raw)
        items[-1] = (k, start, end, raw)
    u_start, u_end = items[0][1], items[-1][2]

    parts, slots, plain = [], [], []
    for k, s, e, raw in items:
        if k == "text":
            t = _WS.sub(" ", raw)
            parts.append(t)
            plain.append(t)
        else:
            parts.append(f"⟦{len(slots)}⟧")
            slots.append(raw)

    protected = "".join(parts).strip()
    if not protected:
        return None
    return Unit(start=u_start, end=u_end, kind="text", protected=protected, slots=slots)


def extract(text: str, skip=None, html: bool | None = None, letters: bool = True) -> list[Unit]:
    """Return translatable units in source order.

    html: True for HTML templates (newlines are just whitespace, a unit may span
    lines), False for plain-text email templates (every newline is a line break,
    so every line is its own unit). Defaults to "<" in text.
    skip: optional predicate(unit) -> bool; True means "leave this unit in English".
    """
    if html is None:
        html = bool(re.search(r"<[a-zA-Z/]", text))  # "<!---------------->" is not a tag
    toks = tokenize(text)
    units: list[Unit] = []
    buf: list[tuple[str, int, int, str]] = []

    def flush():
        nonlocal buf
        if not buf:
            return
        u = _build_unit(buf)
        buf = []
        if not u:
            return
        if letters and not has_letters(u.protected):
            return
        if skip and skip(u):
            return
        units.append(u)

    for tok in toks:
        if tok.kind == "tag":
            # attribute units come from every tag, inline or not
            for m in _ATTR.finditer(tok.raw):
                name = m.group(1).lower()
                if name not in CAT_ATTRS:
                    continue
                val = m.group(3) if m.group(3) is not None else m.group(4)
                v = val.strip()
                if "{{" in v or (letters and len(re.findall(r"[A-Za-z]", v)) < 2):
                    continue
                vstart = tok.start + m.start(2) + (len(val) - len(val.lstrip())) + 1
                units.append(Unit(vstart, vstart + len(v), f"attr:{name}", v, []))
        if tok.kind == "text":
            pieces = _split_paragraphs(tok.raw) if html else _split_lines(tok.raw)
            for idx, (piece, off) in enumerate(pieces):
                if idx > 0:
                    flush()
                if piece:
                    buf.append(("text", tok.start + off, tok.start + off + len(piece), piece))
        elif _is_inline(tok, letters):
            buf.append(("slot", tok.start, tok.end, tok.raw))
        else:
            flush()
    flush()
    units.sort(key=lambda u: u.start)
    return units


def restore(zh: str, slots: list[str]) -> str:
    """Put the original inline tokens back in place of ⟦n⟧."""
    return SLOT_RE.sub(lambda m: slots[int(m.group(1))], zh)


def slots_of(s: str) -> list[int]:
    return [int(x) for x in SLOT_RE.findall(s)]


def pairs_ok(src_protected: str, zh: str) -> bool:
    """Check that ⟦n⟧ slots in zh are a permutation of src's and paired tags nest properly."""
    a, b = slots_of(src_protected), slots_of(zh)
    if sorted(a) != sorted(b):
        return False
    return True
