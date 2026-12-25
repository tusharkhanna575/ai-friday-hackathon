"""Structure-aware chunking for maintenance documents.

1. Drop page numbers and running headers/footers.
2. Split at headings, so a chunk never mixes two topics.
3. Give each definition ("Torque [Nm]: ...") its own chunk.
4. Keep procedures and lists together, in order.
5. Split anything still too long between steps or sentences, never mid-sentence,
   repeating the last short unit as overlap.
6. Prefix every chunk with its heading path, so it makes sense on its own.
"""

import re
from collections import Counter
from dataclasses import dataclass

# all-MiniLM-L6-v2 ignores input past 256 tokens, roughly 1000 characters of
# English. 800 leaves room for unit- and number-heavy text.
MAX_CHARS = 800
MAX_OVERLAP_CHARS = 200

_MARKDOWN = re.compile(r"^(#{1,6})\s+(.+)$")
_NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(.+)$")
_TIER = re.compile(r"^[A-Z]\s*->\s*\S")
_BULLET = re.compile(r"^(?:[-*]\s+|[^\w\s'\"(\[#<>*-]\s*(?=\w))")
_STEP = re.compile(r"^(?:step\s+)?\d+[.):]\s+\S", re.I)
_DEFINITION = re.compile(r"^[^:.]{2,60}:\s+\S")
_PAGE_NUMBER = re.compile(r"^(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?$", re.I)
# Sentence end, but not the dot of a step number such as "1."
_SENTENCE_END = re.compile(r"(?<=[.!?])(?<!\b\d\.)(?<!\b\d\d\.)\s+")


@dataclass(frozen=True)
class Chunk:
    text: str
    page: int
    section: str


def _shape(line: str) -> str:
    """The line with numbers masked, so "Page 1" and "Page 2" match."""
    return re.sub(r"\d+", "#", line)


def _strip_furniture(pages: list[str]) -> list[list[str]]:
    """Remove page numbers and lines repeated at the edge of most pages."""
    split = [[line.strip() for line in page.splitlines() if line.strip()] for page in pages]
    edges = Counter(s for lines in split for s in {_shape(line) for line in lines[:2] + lines[-2:]})
    repeated = {s for s, n in edges.items() if len(pages) >= 3 and n >= 0.6 * len(pages)}
    cleaned = []
    for lines in split:
        last = len(lines) - 1
        cleaned.append([
            line for i, line in enumerate(lines)
            if not ((i < 2 or i > last - 2) and (_shape(line) in repeated or _PAGE_NUMBER.match(line)))
        ])
    return cleaned


def _is_title(text: str) -> bool:
    if len(text) > 80 or text[-1] in ".;:,":
        return False
    long_words = [w for w in re.findall(r"[A-Za-z][\w-]*", text) if len(w) > 3]
    return bool(long_words) and sum(w[0].isupper() for w in long_words) >= 0.6 * len(long_words)


class _Headings:
    """Tracks the current heading path, e.g. '4. Pumps > 4.2 Seal Replacement'."""

    def __init__(self):
        self.path: list[tuple[int, str]] = []
        self.last_top = 0

    def accept(self, line: str) -> bool:
        if match := _MARKDOWN.match(line):
            level, title = len(match[1]), match[2]
        elif (match := _NUMBERED.match(line)) and _is_title(match[2]):
            parts = match[1].split(".")
            level, title = len(parts), line
            if level == 1:
                # Numbered steps restart at 1; top-level sections carry on counting.
                if int(parts[0]) != self.last_top + 1:
                    return False
                self.last_top += 1
        else:
            return False
        self.path = [h for h in self.path if h[0] < level] + [(level, title)]
        return True

    @property
    def section(self) -> str:
        return " > ".join(title for _, title in self.path)

    @property
    def context(self) -> str:
        return re.sub(r"(^|> )\d+(?:\.\d+)*\.?\s+", r"\1", self.section)


def _size(items: list[tuple[int, str]]) -> int:
    return sum(len(text) + 1 for _, text in items)


def _pack(units: list[tuple[int, str]], limit: int) -> list[tuple[int, str]]:
    """Join (page, unit) pairs into bodies of at most `limit` characters."""
    pieces = []
    for page, unit in units:
        sentences = _SENTENCE_END.split(unit) if len(unit) > limit else [unit]
        for sentence in sentences:
            while len(sentence) > limit:  # no sentence breaks, e.g. a flattened table
                cut = sentence.rfind(" ", 1, limit + 1)
                cut = cut if cut > 0 else limit
                pieces.append((page, sentence[:cut]))
                sentence = sentence[cut:].strip()
            if sentence:
                pieces.append((page, sentence))

    bodies, current = [], []
    for piece in pieces:
        if current and _size(current) + len(piece[1]) > limit:
            bodies.append(current)
            overlap = current[-1:]
            fits = len(overlap[0][1]) <= MAX_OVERLAP_CHARS and _size(overlap) + len(piece[1]) <= limit
            current = overlap if fits else []
        current = current + [piece]
    if current:
        bodies.append(current)
    return [(body[0][0], " ".join(text for _, text in body)) for body in bodies]


def chunk_pages(pages: list[str], max_chars: int = MAX_CHARS) -> list[Chunk]:
    chunks: list[Chunk] = []
    headings = _Headings()
    units: list[tuple[int, str]] = []
    in_definition = False

    def flush():
        prefix = f"{headings.context}: " if headings.context else ""
        for page, body in _pack(units, max(max_chars - len(prefix), 200)):
            chunks.append(Chunk(prefix + body, page, headings.section))
        units.clear()

    for number, lines in enumerate(_strip_furniture(pages), start=1):
        for line in lines:
            before = (headings.path, headings.last_top)
            if headings.accept(line):
                after = (headings.path, headings.last_top)
                headings.path, headings.last_top = before
                flush()
                headings.path, headings.last_top = after
                in_definition = False
                continue

            bullet = _BULLET.match(line)
            text = line[bullet.end():] if bullet else line
            if _TIER.match(line) or (bullet and _DEFINITION.match(text)):
                flush()
                in_definition = True
                units.append((number, text))
            elif bullet or _STEP.match(line):
                if bullet and in_definition:
                    flush()
                    in_definition = False
                units.append((number, text))
            elif units:
                page, previous = units[-1]
                units[-1] = (page, f"{previous} {line}")
            else:
                units.append((number, line))
    flush()
    return chunks
