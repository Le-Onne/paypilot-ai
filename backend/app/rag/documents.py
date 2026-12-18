"""Load the Markdown knowledge base from data/documentation/.

Each file has a small "front matter" header with metadata:

    ---
    doc_id: rc-issuer-declines
    title: Issuer decline response codes (ISO 8583)
    category: response_code
    codes: 05, 14, 51
    ---
    # Markdown body...

The metadata is kept next to every chunk in ChromaDB, so search results can
say where they came from (citations) and can be filtered (e.g. category).
"""

from dataclasses import dataclass, field
from pathlib import Path

REQUIRED_FIELDS = ("doc_id", "title", "category")
CATEGORIES = {"response_code", "concept", "runbook", "policy"}


@dataclass(frozen=True)
class Document:
    doc_id: str
    title: str
    category: str
    source: str  # path relative to the docs folder, e.g. "runbooks/gateway_timeout_investigation.md"
    body: str  # the Markdown after the front matter
    codes: list[str] = field(default_factory=list)  # response codes this doc covers


def parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Split a file into (metadata, body).

    Only simple `key: value` lines are supported, which is all we need
    (a full YAML parser would be overkill here).
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text

    metadata: dict[str, str] = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            body = "\n".join(lines[i + 1 :]).strip()
            return metadata, body
        if ":" in line:
            key, value = line.split(":", 1)
            metadata[key.strip()] = value.split("#", 1)[0].strip()  # allow trailing comments
    raise ValueError("Front matter starts with '---' but is never closed")


def load_document(path: Path, docs_dir: Path) -> Document:
    metadata, body = parse_front_matter(path.read_text(encoding="utf-8"))
    missing = [name for name in REQUIRED_FIELDS if not metadata.get(name)]
    if missing:
        raise ValueError(f"{path.name}: missing front matter field(s) {missing}")
    if metadata["category"] not in CATEGORIES:
        raise ValueError(f"{path.name}: unknown category {metadata['category']!r}")

    codes = [code.strip() for code in metadata.get("codes", "").split(",") if code.strip()]
    return Document(
        doc_id=metadata["doc_id"],
        title=metadata["title"],
        category=metadata["category"],
        source=path.relative_to(docs_dir).as_posix(),
        body=body,
        codes=codes,
    )


def load_documents(docs_dir: Path) -> list[Document]:
    """Load every .md file under docs_dir (sorted, so the order is stable).

    README.md files describe the folder itself and are skipped.
    """
    paths = sorted(p for p in docs_dir.rglob("*.md") if p.name.lower() != "readme.md")
    documents = [load_document(path, docs_dir) for path in paths]

    ids = [doc.doc_id for doc in documents]
    duplicates = {doc_id for doc_id in ids if ids.count(doc_id) > 1}
    if duplicates:
        raise ValueError(f"Duplicate doc_id(s): {sorted(duplicates)}")
    return documents
