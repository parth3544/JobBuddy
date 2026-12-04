"""
RAG Ingestor — turns raw content (PDF bytes, Q&A pairs) into text chunks
ready for embedding.

WHY CHUNK TEXT?
Embedding models have a token limit (Gemini text-embedding-004 ≈ 2048 tokens).
More importantly, smaller chunks produce more precise retrieval — a 500-char
chunk about "Python experience" will score higher for that query than a 3-page
chunk that mentions Python once in the middle.

WHY OVERLAP?
Chunking at hard boundaries can split a sentence across two chunks, losing
context. A 50-char overlap means each chunk shares a little context with its
neighbours, so the meaning at the boundary is preserved.
"""
import io
import re

from pypdf import PdfReader
from langchain_text_splitters import RecursiveCharacterTextSplitter


CHUNK_SIZE = 500    # characters per chunk
CHUNK_OVERLAP = 50  # characters shared between adjacent chunks


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages = [page.extract_text() or "" for page in reader.pages]
    raw = "\n\n".join(pages)
    return _clean_text(raw)


def _clean_text(text: str) -> str:
    # Collapse 3+ consecutive newlines into two (paragraph breaks)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Collapse runs of spaces/tabs
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def chunk_text(text: str) -> list[str]:
    """
    Split text into overlapping chunks using LangChain's
    RecursiveCharacterTextSplitter. It tries to split at paragraph →
    sentence → word boundaries in that order, so chunks are semantically
    coherent.
    """
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    return splitter.split_text(text)


def qa_to_chunks(question: str, answer: str) -> list[str]:
    """
    Format a Q&A pair as a single retrievable chunk.
    Stored as "Q: ...\nA: ..." so the retriever can match either
    the question or the answer vocabulary.
    """
    return [f"Q: {question}\nA: {answer}"]
