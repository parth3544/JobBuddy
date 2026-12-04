"""
RAG Embedder — converts text chunks into vector embeddings and stores them
in ChromaDB.

WHAT IS AN EMBEDDING?
A vector (list of ~768 floats) that encodes the semantic meaning of a piece
of text. Two texts with similar meaning produce vectors that are close
together in this high-dimensional space (measured by cosine similarity).
"Python programming" and "coding in Python" will be near each other;
"Python programming" and "banana recipes" will be far apart.

COLLECTION STRATEGY:
Each user gets their own ChromaDB collection named by their UUID.
This gives per-user isolation — one user's resume never bleeds into another's
search results.

SOURCE TAGGING:
Every stored chunk is tagged with `source`: "resume" or "qa".
When we re-upload a resume we can delete only the "resume" chunks and
re-insert fresh ones, without touching the Q&A entries.
"""
from __future__ import annotations

import chromadb

from app.config import settings


def _get_client() -> chromadb.HttpClient:
    return chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)


def _collection_name(user_id: str) -> str:
    # ChromaDB collection names must be 3-63 chars, start/end with alphanumeric
    return f"u{user_id.replace('-', '')}"


def _get_embedding_fn(provider: str, api_key: str):
    """
    Returns a LangChain Embeddings object for the user's chosen provider.
    Called once per operation — no persistent state.
    """
    if provider == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        # gemini-embedding-001 is the correct model name for this API key.
        # (text-embedding-004 and embedding-001 are not available on all keys)
        return GoogleGenerativeAIEmbeddings(
            model="models/gemini-embedding-001",
            google_api_key=api_key,
        )
    if provider == "openai":
        from langchain_openai import OpenAIEmbeddings
        return OpenAIEmbeddings(
            model="text-embedding-3-small",
            api_key=api_key,
        )
    raise ValueError(f"Unsupported embedding provider: {provider!r}. Use 'gemini' or 'openai'.")


def store_chunks(
    user_id: str,
    chunks: list[str],
    source: str,
    provider: str,
    api_key: str,
) -> int:
    """
    Embed `chunks` and upsert them into the user's ChromaDB collection.
    Returns the number of chunks stored.
    `source` should be "resume" or "qa:{qa_id}" to allow targeted deletion.
    """
    if not chunks:
        return 0

    embed_fn = _get_embedding_fn(provider, api_key)
    vectors = embed_fn.embed_documents(chunks)

    client = _get_client()
    collection = client.get_or_create_collection(
        name=_collection_name(user_id),
        metadata={"hnsw:space": "cosine"},
    )

    # Stable IDs so re-uploading the same source replaces existing chunks
    ids = [f"{source}_{i}" for i in range(len(chunks))]
    collection.upsert(
        ids=ids,
        embeddings=vectors,
        documents=chunks,
        metadatas=[{"source": source, "user_id": user_id} for _ in chunks],
    )
    return len(chunks)


def delete_source(user_id: str, source_prefix: str) -> None:
    """
    Delete all chunks whose ID starts with `source_prefix`.
    Used to clear old resume chunks before re-embedding a new upload.
    """
    client = _get_client()
    try:
        collection = client.get_collection(_collection_name(user_id))
    except Exception:
        return  # Collection doesn't exist yet — nothing to delete

    # ChromaDB requires fetching IDs before deleting by prefix
    results = collection.get(where={"source": {"$eq": source_prefix.rstrip("_")}})
    if results["ids"]:
        collection.delete(ids=results["ids"])


def get_collection_stats(user_id: str) -> dict:
    client = _get_client()
    try:
        collection = client.get_collection(_collection_name(user_id))
        return {"total_chunks": collection.count(), "collection": _collection_name(user_id)}
    except Exception:
        return {"total_chunks": 0, "collection": _collection_name(user_id)}


def list_sources(user_id: str) -> dict[str, int]:
    """
    Return {source_name: chunk_count} for every source in the user's collection.
    Used by the UI to show what's indexed and allow targeted deletion.
    """
    client = _get_client()
    try:
        collection = client.get_collection(_collection_name(user_id))
        results = collection.get(include=["metadatas"])
        counts: dict[str, int] = {}
        for meta in results.get("metadatas") or []:
            src = (meta or {}).get("source", "unknown")
            counts[src] = counts.get(src, 0) + 1
        return counts
    except Exception:
        return {}


def delete_all(user_id: str) -> None:
    """
    Delete the entire ChromaDB collection for a user.
    Password verification must happen at the route layer — this function
    assumes authorization has already been confirmed.
    """
    client = _get_client()
    try:
        client.delete_collection(_collection_name(user_id))
    except Exception:
        pass  # Already gone
