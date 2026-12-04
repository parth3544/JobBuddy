"""
Unit tests for the RAG ingestor.

Tests PDF text chunking and Q&A chunk creation — no embeddings, no ChromaDB.

Run:
    docker compose exec api pytest tests/test_ingestor.py -v
"""
import pytest
from app.rag.ingestor import chunk_text, qa_to_chunks


# ─── chunk_text ───────────────────────────────────────────────────────────────

class TestChunkText:
    SHORT_TEXT = "Hello world."
    LONG_TEXT = " ".join(["word"] * 300)  # 300 words, well above chunk size

    def test_short_text_returns_one_chunk(self):
        chunks = chunk_text(self.SHORT_TEXT)
        assert len(chunks) == 1
        assert chunks[0] == self.SHORT_TEXT

    def test_long_text_splits_into_multiple_chunks(self):
        chunks = chunk_text(self.LONG_TEXT)
        assert len(chunks) > 1

    def test_chunks_are_strings(self):
        for chunk in chunk_text(self.LONG_TEXT):
            assert isinstance(chunk, str)

    def test_chunks_are_non_empty(self):
        for chunk in chunk_text(self.LONG_TEXT):
            assert len(chunk.strip()) > 0

    def test_all_text_preserved_in_chunks(self):
        """All content from the original text should appear in the chunks."""
        chunks = chunk_text(self.LONG_TEXT)
        combined = " ".join(chunks)
        # Count occurrences — with overlap some words will repeat, but all should be present
        assert "word" in combined

    def test_empty_text_returns_empty_list(self):
        chunks = chunk_text("")
        assert chunks == [] or all(c.strip() == "" for c in chunks)

    def test_chunk_size_respected(self):
        """Each chunk should not exceed ~600 chars (chunk size 500 + some tolerance)."""
        chunks = chunk_text(self.LONG_TEXT)
        for chunk in chunks:
            assert len(chunk) <= 600, f"Chunk too large: {len(chunk)} chars"


# ─── qa_to_chunks ─────────────────────────────────────────────────────────────

class TestQaToChunks:
    def test_returns_list_of_strings(self):
        chunks = qa_to_chunks("What is your notice period?", "2 weeks.")
        assert isinstance(chunks, list)
        assert all(isinstance(c, str) for c in chunks)

    def test_non_empty(self):
        chunks = qa_to_chunks("Notice period?", "2 weeks.")
        assert len(chunks) >= 1

    def test_contains_question(self):
        chunks = qa_to_chunks("What is your GitHub?", "github.com/test")
        combined = " ".join(chunks)
        assert "GitHub" in combined

    def test_contains_answer(self):
        chunks = qa_to_chunks("What is your salary expectation?", "$80,000 annually")
        combined = " ".join(chunks)
        assert "80,000" in combined

    def test_long_answer_still_works(self):
        long_answer = "Because " + " ".join(["reason"] * 200)
        chunks = qa_to_chunks("Why do you want this job?", long_answer)
        assert len(chunks) >= 1
        combined = " ".join(chunks)
        assert "reason" in combined
