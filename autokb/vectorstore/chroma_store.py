"""Chroma vector store wrapper with incremental add support."""

from __future__ import annotations

import hashlib
from pathlib import Path

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings

from autokb.config import resolve_path, settings


class ChromaStore:
    """Wrapper around Chroma vector store for knowledge base operations."""

    def __init__(self) -> None:
        self._persist_dir = resolve_path(settings.chroma_persist_dir)
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        self._collection_name = settings.chroma_collection_name
        self._embedding = self._create_embedding()
        self._store = self._load_or_create()

    def _create_embedding(self) -> any:
        """Create embedding function based on settings."""
        if settings.embedding_provider == "huggingface":
            from langchain_community.embeddings import HuggingFaceEmbeddings

            return HuggingFaceEmbeddings(model_name=settings.huggingface_embedding_model)
        else:
            # OpenAI compatible (default)
            return OpenAIEmbeddings(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
            )

    def _load_or_create(self) -> Chroma:
        """Load existing Chroma store or create new one."""
        return Chroma(
            collection_name=self._collection_name,
            embedding_function=self._embedding,
            persist_directory=str(self._persist_dir),
        )

    def add_chunks(self, chunks: list[dict]) -> int:
        """Add document chunks to the vector store.

        Args:
            chunks: List of dicts with 'content' and 'metadata' keys.

        Returns:
            Number of chunks successfully indexed.
        """
        if not chunks:
            return 0

        documents = []
        ids = []

        for chunk in chunks:
            content = chunk.get("content", "")
            metadata = chunk.get("metadata", {})

            # Generate stable ID from content
            chunk_id = metadata.get("chunk_id") or hashlib.md5(
                content.encode()
            ).hexdigest()[:16]

            doc = Document(
                page_content=content,
                metadata=metadata,
            )
            documents.append(doc)
            ids.append(chunk_id)

        self._store.add_documents(documents, ids=ids)
        return len(documents)

    def query(self, query_text: str, k: int = 5) -> list[dict]:
        """Query the vector store for similar documents.

        Args:
            query_text: Query text.
            k: Number of results to return.

        Returns:
            List of dicts with 'content', 'metadata', and 'score' keys.
        """
        results = self._store.similarity_search_with_score(query_text, k=k)

        output = []
        for doc, score in results:
            output.append(
                {
                    "content": doc.page_content,
                    "metadata": doc.metadata,
                    "score": float(score),
                }
            )

        return output

    def get_collection_count(self) -> int:
        """Get the total number of documents in the collection."""
        return self._store._collection.count()

    def get_all_sources(self) -> list[str]:
        """Get all unique source file paths in the collection."""
        collection = self._store._collection
        results = collection.get(include=["metadatas"])
        sources = set()
        for meta in results.get("metadatas", []):
            if meta and "source" in meta:
                sources.add(meta["source"])
        return sorted(sources)

    def delete_by_source(self, source: str) -> int:
        """Delete all documents from a specific source file.

        Args:
            source: Source file path to delete.

        Returns:
            Number of documents deleted.
        """
        collection = self._store._collection
        results = collection.get(
            where={"source": source},
            include=["metadatas"],
        )
        ids = results.get("ids", [])
        if ids:
            collection.delete(ids=ids)
        return len(ids)
