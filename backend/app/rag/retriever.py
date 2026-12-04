"""
RAG Retriever — given a natural language query, finds the most semantically
relevant chunks from the user's ChromaDB collection.

HOW SIMILARITY SEARCH WORKS:
1. Embed the query using the same model used during ingestion.
2. ChromaDB computes cosine similarity between the query vector and all stored
   chunk vectors (using an HNSW index for speed).
3. Returns the top-K closest chunks.

The returned chunks become the context fed to the LLM in Phase 3. The better
the retrieval, the better the AI's answers.
"""
from __future__ import annotations

import chromadb

from app.config import settings


def _collection_name(user_id: str) -> str:
    return f"u{user_id.replace('-', '')}"


def _get_embedding_fn(provider: str, api_key: str):
    # Must be the SAME model the embedder used at ingestion: a different model
    # gives vectors of another size/space, so every search failed or returned
    # noise. (This used text-embedding-004 while the embedder used
    # gemini-embedding-001, which many free Gemini keys are limited to.)
    from app.rag.embedder import _get_embedding_fn as _ingest_embedding_fn
    return _ingest_embedding_fn(provider, api_key)


def retrieve(
    user_id: str,
    query: str,
    provider: str,
    api_key: str,
    top_k: int = 5,
    source_filter: str | None = None,
) -> list[dict]:
    """
    Returns up to `top_k` relevant chunks for the query.
    Each result has: {"text": str, "source": str, "distance": float}
    Lower distance = more similar (0.0 is identical, 1.0 is completely different).

    `source_filter` narrows results to a specific source tag (e.g. "resume").
    """
    client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)

    try:
        collection = client.get_collection(_collection_name(user_id))
    except Exception:
        return []  # No collection yet — user hasn't uploaded anything

    embed_fn = _get_embedding_fn(provider, api_key)
    query_vector = embed_fn.embed_query(query)

    where_filter = {"source": {"$eq": source_filter}} if source_filter else None

    results = collection.query(
        query_embeddings=[query_vector],
        n_results=min(top_k, collection.count() or 1),
        include=["documents", "metadatas", "distances"],
        where=where_filter,
    )

    chunks = []
    for doc, meta, dist in zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        chunks.append({
            "text": doc,
            "source": meta.get("source", "unknown"),
            "distance": round(dist, 4),
        })

    return chunks
