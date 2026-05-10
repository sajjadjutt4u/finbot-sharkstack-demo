import os
import logging
from pathlib import Path
from typing import List

import chromadb
from chromadb.utils import embedding_functions

logger = logging.getLogger(__name__)

DOCS_DIR   = Path(__file__).parent.parent.parent / "docs"
CHROMA_DIR = Path(__file__).parent.parent.parent / "data" / "chroma"

COLLECTION_NAME = "finance_kb"


def _embedding_fn():
    """
    Free local embeddings via sentence-transformers.
    Falls back to OpenAI if OPENAI_API_KEY is set (better quality but costs money).
    """
    openai_key = os.getenv("OPENAI_API_KEY", "")
    if openai_key.startswith("sk-"):
        return embedding_functions.OpenAIEmbeddingFunction(
            api_key=openai_key,
            model_name="text-embedding-3-small",
        )
    return embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name="all-MiniLM-L6-v2"
    )


def _chroma_client():
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(CHROMA_DIR))


def _split_into_chunks(text: str, max_chars: int = 800, overlap: int = 100) -> List[str]:
    """
    Paragraph-aware splitting with character overlap between chunks.
    Keeps related sentences together instead of cutting mid-thought.
    """
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks, current = [], ""

    for para in paragraphs:
        if len(current) + len(para) <= max_chars:
            current += para + "\n\n"
        else:
            if current.strip():
                chunks.append(current.strip())
            # carry forward a small overlap so context isn't lost at boundaries
            current = current[-overlap:] + para + "\n\n"

    if current.strip():
        chunks.append(current.strip())

    return chunks


def ingest(force: bool = False) -> int:
    """
    Read all .md files from /docs, chunk them, embed, and store in ChromaDB.
    Skips ingest if data already exists unless force=True.
    """
    client = _chroma_client()
    ef     = _embedding_fn()

    existing = [c.name for c in client.list_collections()]

    if COLLECTION_NAME in existing and not force:
        col   = client.get_collection(COLLECTION_NAME, embedding_function=ef)
        count = col.count()
        if count > 0:
            logger.info(f"RAG already has {count} chunks — skipping ingest.")
            return count
        client.delete_collection(COLLECTION_NAME)

    if COLLECTION_NAME in existing:
        client.delete_collection(COLLECTION_NAME)

    col = client.create_collection(
        COLLECTION_NAME,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )

    md_files = list(DOCS_DIR.glob("*.md"))
    if not md_files:
        logger.warning(f"No .md files found in {DOCS_DIR}")
        return 0

    ids, texts, metas = [], [], []

    for f in md_files:
        content = f.read_text(encoding="utf-8")
        chunks  = _split_into_chunks(content)
        title   = f.stem.replace("_", " ").title()

        for i, chunk in enumerate(chunks):
            ids.append(f"{f.stem}__{i}")
            texts.append(chunk)
            metas.append({"source": f.name, "title": title, "chunk": i})

    # insert in batches so we don't hit any size limits
    batch = 40
    for i in range(0, len(texts), batch):
        col.add(
            documents=ids[i:i+batch],   # chromadb wants string ids
            ids=ids[i:i+batch],
            metadatas=metas[i:i+batch],
        )
        # override: add actual text
        col.update(
            ids=ids[i:i+batch],
            documents=texts[i:i+batch],
        )

    logger.info(f"Ingested {len(texts)} chunks from {len(md_files)} documents.")
    return len(texts)


def retrieve(query: str, top_k: int = 3) -> str:
    """
    Similarity search against the knowledge base.
    Returns a formatted string ready to paste into a prompt.
    """
    client = _chroma_client()
    ef     = _embedding_fn()

    try:
        col = client.get_collection(COLLECTION_NAME, embedding_function=ef)
    except Exception:
        logger.info("Collection missing — running ingest first.")
        ingest()
        col = client.get_collection(COLLECTION_NAME, embedding_function=ef)

    k = min(top_k, col.count())
    if k == 0:
        return "No relevant information found."

    results = col.query(query_texts=[query], n_results=k)

    parts = []
    for doc, meta in zip(results["documents"][0], results["metadatas"][0]):
        parts.append(f"[{meta['title']}]\n{doc}")

    return "\n\n---\n\n".join(parts)
