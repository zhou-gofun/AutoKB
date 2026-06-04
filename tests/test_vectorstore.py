"""Tests for vector store."""

import tempfile
from pathlib import Path

import pytest

from autokb.vectorstore.chroma_store import ChromaStore


class TestChromaStore:
    @pytest.fixture
    def store(self, tmp_path, monkeypatch):
        """Create a temporary ChromaStore for testing."""
        monkeypatch.setattr("autokb.vectorstore.chroma_store.settings.chroma_persist_dir", str(tmp_path / "test_db"))
        monkeypatch.setattr(
            "autokb.vectorstore.chroma_store.settings.embedding_provider", "openai"
        )
        monkeypatch.setattr(
            "autokb.vectorstore.chroma_store.settings.openai_api_key", "test-key"
        )
        monkeypatch.setattr(
            "autokb.vectorstore.chroma_store.settings.openai_base_url",
            "https://api.openai.com/v1",
        )
        # Use a minimal embedding function for testing
        from unittest.mock import MagicMock
        from langchain_core.embeddings import Embeddings

        class FakeEmbeddings(Embeddings):
            def embed_documents(self, texts):
                return [[0.1] * 10 for _ in texts]

            def embed_query(self, text):
                return [0.1] * 10

        monkeypatch.setattr(
            "autokb.vectorstore.chroma_store.ChromaStore._create_embedding",
            lambda self: FakeEmbeddings(),
        )
        store = ChromaStore()
        return store

    def test_add_chunks(self, store):
        chunks = [
            {"content": "测试文档1", "metadata": {"source": "test.md"}},
            {"content": "测试文档2", "metadata": {"source": "test.md"}},
        ]
        count = store.add_chunks(chunks)
        assert count == 2
        assert store.get_collection_count() == 2

    def test_get_sources(self, store):
        chunks = [
            {"content": "文档A", "metadata": {"source": "a.md"}},
            {"content": "文档B", "metadata": {"source": "b.md"}},
        ]
        store.add_chunks(chunks)
        sources = store.get_all_sources()
        assert "a.md" in sources
        assert "b.md" in sources

    def test_delete_by_source(self, store):
        chunks = [
            {"content": "文档A", "metadata": {"source": "a.md"}},
            {"content": "文档B", "metadata": {"source": "b.md"}},
        ]
        store.add_chunks(chunks)
        deleted = store.delete_by_source("a.md")
        assert deleted == 1
        assert store.get_collection_count() == 1
