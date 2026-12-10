"""Structure-aware chunker for Markdown (Docling output).

Rules:
  * Headings start new chunks (tiny sections are merged forward) and form `heading_path`.
  * Tables are never split mid-row; big tables are split by row groups with the header repeated.
  * Paragraphs are packed up to the token budget; oversized ones split on sentences, then words,
    with a small overlap between consecutive pieces of the same section.
  * Chunks never cross page boundaries, so `page_number` is always exact.
No third-party imports: the token counter is injected (real tokenizer in production).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

TokenCounter = Callable[[str], int]


def approx_token_count(text: str) -> int:
    return int(len(text.split()) * 1.3) + (1 if text else 0)


@dataclass
class PageText:
    page_number: int
    markdown: str


@dataclass
class Chunk:
    text: str
    page_number: int
    heading_path: list[str] = field(default_factory=list)
    kind: str = "text"                   # text | table | table_rows
    location: str | None = None          # e.g. "Sheet1 rows 1-20" for spreadsheets
    pii_types: list[str] = field(default_factory=list)

    def embed_text(self) -> str:
        """Text that gets embedded: chunk plus its heading trail for context."""
        prefix = " > ".join(self.heading_path)
        return f"{prefix}\n{self.text}" if prefix else self.text


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_TABLE_SEP = re.compile(r"^\|?[\s:|-]+\|?$")


def parse_blocks(md: str) -> list[tuple[str, str, int]]:
    """Markdown -> [(kind, text, heading_level)] with kind in heading|table|paragraph."""
    lines = md.splitlines()
    blocks: list[tuple[str, str, int]] = []
    para: list[str] = []
    fence: list[str] = []
    in_fence = False
    i = 0

    def flush_para() -> None:
        if para:
            blocks.append(("paragraph", "\n".join(para), 0))
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if in_fence:
            fence.append(line)
            if stripped.startswith("```"):
                blocks.append(("paragraph", "\n".join(fence), 0))
                fence, in_fence = [], False
            i += 1
            continue
        if stripped.startswith("```"):
            flush_para()
            in_fence, fence = True, [line]
            i += 1
            continue
        m = _HEADING.match(line)
        if m:
            flush_para()
            blocks.append(("heading", m.group(2).strip(), len(m.group(1))))
            i += 1
            continue
        if stripped.startswith("|"):
            flush_para()
            tbl = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                tbl.append(lines[i].rstrip())
                i += 1
            blocks.append(("table", "\n".join(tbl), 0))
            continue
        if not stripped:
            flush_para()
        else:
            para.append(line.rstrip())
        i += 1
    flush_para()
    if fence:
        blocks.append(("paragraph", "\n".join(fence), 0))
    return blocks


def split_words(text: str, budget: int, counter: TokenCounter) -> list[str]:
    """Last-resort splitter for text with no usable sentence boundaries."""
    pieces, cur, cur_t = [], [], 0
    for w in text.split():
        wt = max(counter(w), 1)
        if cur and cur_t + wt > budget:
            pieces.append(" ".join(cur))
            cur, cur_t = [], 0
        cur.append(w)
        cur_t += wt
    if cur:
        pieces.append(" ".join(cur))
    return pieces


class _Chunker:
    def __init__(self, counter: TokenCounter, target: int, overlap: int):
        self.count = counter
        self.target = target
        self.overlap = overlap
        self.min_tokens = max(target // 4, 1)
        self.stack: list[tuple[int, str]] = []
        self.out: list[Chunk] = []
        self.page = 1
        self._reset_buffer()

    # -- state helpers ---------------------------------------------------------------------
    def path(self) -> list[str]:
        return [t for _, t in self.stack]

    def budget(self) -> int:
        prefix = self.count(" > ".join(self.path())) if self.stack else 0
        return max(self.target - prefix, self.target // 2)

    def _reset_buffer(self) -> None:
        self.buf: list[str] = []
        self.has_body = False
        self.buf_path = self.path()

    def _buf_tokens(self) -> int:
        return self.count("\n\n".join(self.buf)) if self.buf else 0

    def overlap_tail(self, text: str) -> str:
        if self.overlap <= 0:
            return ""
        tail: list[str] = []
        for w in reversed(text.split()):
            tail.insert(0, w)
            if self.count(" ".join(tail)) >= self.overlap:
                break
        return " ".join(tail)

    def flush(self) -> str | None:
        """Emit the buffer as a chunk (heading-only buffers are dropped: their text
        survives in the heading_path of whatever follows)."""
        text = "\n\n".join(self.buf).strip()
        emitted = None
        if text and self.has_body:
            self.out.append(Chunk(text, self.page, list(self.buf_path)))
            emitted = text
        self._reset_buffer()
        return emitted

    # -- block handlers --------------------------------------------------------------------
    def heading(self, level: int, text: str) -> None:
        if self._buf_tokens() >= self.min_tokens:
            self.flush()
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        self.stack.append((level, text))
        if not self.buf:
            self.buf_path = self.path()
        self.buf.append(text)

    def table(self, text: str) -> None:
        self.flush()
        for piece in self._split_table(text, self.budget()):
            self.out.append(Chunk(piece, self.page, self.path(), "table"))
        self._reset_buffer()

    def paragraph(self, text: str) -> None:
        b = self.budget()
        if self.count(text) > b:
            self.flush()
            for piece in self._split_text(text, b):
                self.out.append(Chunk(piece, self.page, self.path(), "text"))
            self._reset_buffer()
            return
        if self.buf and self.count("\n\n".join(self.buf + [text])) > b:
            prev = self.flush()
            tail = self.overlap_tail(prev) if prev else ""
            if tail:
                self.buf = [tail]
        if not self.has_body:
            self.buf_path = self.path()   # chunk is labelled by the section its first body text is in
        self.buf.append(text)
        self.has_body = True

    # -- splitting -------------------------------------------------------------------------
    def _split_text(self, text: str, b: int) -> list[str]:
        sentences = [s for s in re.split(r"(?<=[.!?])\s+|\n", text) if s.strip()]
        pieces, cur, cur_t = [], [], 0
        for s in sentences:
            st = self.count(s)
            if st > b:
                if cur:
                    pieces.append(" ".join(cur))
                    cur, cur_t = [], 0
                pieces.extend(split_words(s, b, self.count))
                continue
            if cur and cur_t + st > b:
                joined = " ".join(cur)
                pieces.append(joined)
                tail = self.overlap_tail(joined)
                cur = [tail] if tail else []
                cur_t = self.count(tail) if tail else 0
            cur.append(s)
            cur_t += st
        if cur:
            pieces.append(" ".join(cur))
        return pieces

    def _split_table(self, text: str, b: int) -> list[str]:
        lines = text.split("\n")
        header: list[str] = []
        if len(lines) >= 2 and "-" in lines[1] and _TABLE_SEP.match(lines[1].strip()):
            header = lines[:2]
        rows = lines[len(header):]
        if self.count(text) <= b:
            return [text]
        pieces, cur = [], list(header)
        for row in rows:
            cand = cur + [row]
            if self.count("\n".join(header + [row])) > b:       # single row too large
                if len(cur) > len(header):
                    pieces.append("\n".join(cur))
                pieces.extend(split_words(row, b, self.count))
                cur = list(header)
            elif self.count("\n".join(cand)) > b and len(cur) > len(header):
                pieces.append("\n".join(cur))
                cur = header + [row]
            else:
                cur = cand
        if len(cur) > len(header):
            pieces.append("\n".join(cur))
        return pieces

    def run_page(self, page: PageText) -> None:
        self.page = page.page_number
        self._reset_buffer()
        for kind, text, level in parse_blocks(page.markdown):
            if kind == "heading":
                self.heading(level, text)
            elif kind == "table":
                self.table(text)
            else:
                self.paragraph(text)
        self.flush()


def chunk_pages(
    pages: list[PageText],
    token_counter: TokenCounter = approx_token_count,
    target: int = 400,
    overlap: int = 50,
) -> list[Chunk]:
    c = _Chunker(token_counter, target, overlap)
    for page in pages:
        c.run_page(page)
    return c.out
