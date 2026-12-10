"""Small pure helpers (no third-party imports) so they are trivial to unit test."""
import json
import re

_CITATION = re.compile(r"\[([^\[\]]+?),\s*p\.?\s*(\d+)\]")


def parse_json(text: str | None) -> dict | None:
    """Parse an LLM reply that should be a JSON object; tolerate code fences and chatter."""
    if not text:
        return None
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    candidates = [t]
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        candidates.append(m.group(0))
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        return value if isinstance(value, dict) else None
    return None


def extract_citations(answer: str, sources: list[dict]) -> list[dict]:
    """Map `[Filename, p. N]` markers in the answer to the retrieved sources.

    Markers that do not match a source actually provided to the model are ignored, so the
    citation drawer can never show a source the model merely invented. Order = first appearance.
    """
    out: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for m in _CITATION.finditer(answer):
        fname, page = m.group(1).strip().lower(), int(m.group(2))
        if (fname, page) in seen:
            continue
        for src in sources:                      # sources are in rerank order: best chunk first
            if src["filename"].lower() == fname and int(src["page_number"]) == page:
                seen.add((fname, page))
                out.append(src)
                break
    return out


def split_for_stream(text: str, words_per_piece: int = 4) -> list[str]:
    tokens = re.findall(r"\S+\s*|\s+", text)
    return ["".join(tokens[i:i + words_per_piece]) for i in range(0, len(tokens), words_per_piece)]


def escape_source_text(text: str) -> str:
    """Stop retrieved text from closing our <source> wrapper (prompt-injection hygiene)."""
    return text.replace("</source", "<\\/source").replace("<source", "<\\source")
