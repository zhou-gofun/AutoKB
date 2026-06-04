"""Global configuration for AutoKB."""

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM Provider - Primary (OpenAI compatible)
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o"

    # LLM Provider - Qwen (通义千问)
    qwen_api_key: str = ""
    qwen_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    qwen_model: str = "qwen-vl-max"

    # LLM Provider - DeepSeek
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"

    # Embedding
    embedding_provider: str = "openai"
    huggingface_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Vector Store
    chroma_persist_dir: str = "./data/db"
    chroma_collection_name: str = "autokb_knowledge"

    # Storage Paths
    input_dir: str = "./data/input"
    images_dir: str = "./data/images"

    # Checkpoint
    checkpoint_dir: str = "./data/checkpoints"

    # Processing
    image_context_window: int = 500
    chunk_size: int = 1000
    chunk_overlap: int = 200
    parallel_models: int = 2


# Global settings instance
settings = Settings()


def get_project_root() -> Path:
    """Get the project root directory."""
    return Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def resolve_path(path_str: str) -> Path:
    """Resolve a path string relative to project root if not absolute."""
    path = Path(path_str)
    if path.is_absolute():
        return path
    return get_project_root() / path