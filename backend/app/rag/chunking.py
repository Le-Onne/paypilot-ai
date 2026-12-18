"""Split documents into chunks small enough to embed and to show an LLM.

Why chunk at all? An embedding is one vector for a whole piece of text. If the
piece is a 3-page document, the vector is a blurry average of every topic in
it and the search can't pinpoint "the paragraph about code 51". Small,
single-topic chunks give sharp vectors and short, relevant context.

Strategy (simple and easy to reason about):
1. Split on Markdown `## ` headings. Our docs are written so each section is
   one topic (one response code, one runbook step...).
2. If a section is still longer than `max_chars`, split it on blank lines
   (paragraphs) and pack paragraphs into chunks, repeating the last
   paragraph at the start of the next chunk ("overlap") so a sentence that
   depends on the previous paragraph doesn't lose its context.
3. Prefix every chunk with "Document title > Section" (a "contextual header"),
   so a chunk like "Retryable: no." still says which code it belongs to.
"""

import re
from dataclasses import dataclass

from app.rag.documents import Document

DEFAULT_MAX_CHARS = 1500
DEFAULT_OVERLAP_CHARS = 300

_H2 = re.compile(r"^## +(.+?)\s*$", re.MULTILINE)
_H1 = re.compile(r"^# +.+$", re.MULTILINE)


@dataclass(frozen=True)
class Chunk:
    chunk_id: str  # stable: "<doc_id>::<index>", so re-indexing overwrites instead of duplicating
    doc_id: str
    title: str
    section: str
    category: str
    source: str
    codes: list[str]
    chunk_index: int
    text: str  # what gets embedded and returned (includes the contextual header)


def split_sections(document: Document) -> list[tuple[str, str]]:
    """Return [(section_heading, section_text), ...] for one document.

    Text before the first `## ` heading becomes an "Overview" section.
    """
    body = _H1.sub("", document.body, count=1).strip()  # the # title is already in metadata
    matches = list(_H2.finditer(body))
    sections: list[tuple[str, str]] = []

    intro = body[: matches[0].start()] if matches else body
    if intro.strip():
        sections.append(("Overview", intro.strip()))

    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        text = body[match.end() : end].strip()
        if text:
            sections.append((match.group(1).strip(), text))
    return sections


def split_long_text(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    """Pack paragraphs into pieces of at most ~max_chars, with paragraph overlap."""
    if len(text) <= max_chars:
        return [text]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    current: list[str] = []

    for paragraph in paragraphs:
        candidate = "\n\n".join([*current, paragraph])
        if current and len(candidate) > max_chars:
            pieces.append("\n\n".join(current))
            # Overlap: start the next piece with the previous paragraph if it is short enough.
            last = current[-1]
            current = [last] if len(last) <= overlap_chars else []
        current.append(paragraph)

    if current:
        pieces.append("\n\n".join(current))
    return pieces


def chunk_document(
    document: Document,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section, text in split_sections(document):
        for piece in split_long_text(text, max_chars, overlap_chars):
            index = len(chunks)
            chunks.append(
                Chunk(
                    chunk_id=f"{document.doc_id}::{index:03d}",
                    doc_id=document.doc_id,
                    title=document.title,
                    section=section,
                    category=document.category,
                    source=document.source,
                    codes=document.codes,
                    chunk_index=index,
                    text=f"{document.title} > {section}\n\n{piece}",
                )
            )
    return chunks


def chunk_documents(documents: list[Document], **kwargs) -> list[Chunk]:
    return [chunk for document in documents for chunk in chunk_document(document, **kwargs)]
