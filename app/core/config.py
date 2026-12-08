"""App settings, loaded from environment variables (and `.env` in local dev).

Usage:
    from app.core.config import settings
    settings.database_url
"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # ignore unrelated vars in .env (e.g. ones only docker compose uses)
        env_ignore_empty=True,  # `KEY=` in .env means "not set" -> use the default below
    )

    # --- App ---
    app_name: str = "RAGBase"
    environment: Literal["local", "test", "production"] = "local"
    debug: bool = False
    admin_api_key: SecretStr | None = None

    # --- Postgres (async driver: asyncpg) ---
    database_url: str = "postgresql+asyncpg://rag_base:rag_base@localhost:5432/rag_base"

    # --- Redis (Celery broker + rate limiting) ---
    redis_url: str = "redis://localhost:6379/0"

    # --- Qdrant (vector DB) ---
    qdrant_url: str = "http://localhost:6333"
    # Not needed locally; needed for Qdrant Cloud.
    qdrant_api_key: SecretStr | None = None

    # --- S3-compatible object storage (SeaweedFS locally, AWS S3 / R2 in prod) ---
    # Point at AWS S3 / Cloudflare R2 in prod.
    s3_endpoint_url: str | None = "http://localhost:8333"
    s3_access_key: str = "ragbase"
    s3_secret_key: SecretStr = SecretStr("ragbase-secret")
    s3_bucket: str = "ragbase-uploads"
    s3_region: str = "us-east-1"

    # --- LLM / embeddings ---
    openai_api_key: SecretStr | None = None

    # --- Ingestion ---
    max_upload_bytes: int = 20 * 1024 * 1024  # 20MB
    chunk_size: int = 1000  # characters
    chunk_overlap: int = 200
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    qdrant_collection: str = "chunks"

    # --- Retrieval / generation ---
    sparse_model: str = "Qdrant/bm25"
    reranker_model: str = "BAAI/bge-reranker-base"
    llm_model: str = "gpt-4o-mini"
    llm_max_tokens: int = 800


@lru_cache
def get_settings() -> Settings:
    """Cached so .env is read once. Use as a FastAPI dependency or call directly."""
    return Settings()


settings = get_settings()
