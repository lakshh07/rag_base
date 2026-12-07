from typing import Protocol

from openai import OpenAI

from app.core.config import settings


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class OpenAIEmbedder:
    def __init__(self, model: str, dim: int, api_key: str, batch_size: int = 100) -> None:
        self.model, self.dim, self.batch_size = model, dim, batch_size
        self._client = OpenAI(api_key=api_key, max_retries=3)

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            resp = self._client.embeddings.create(
                model=self.model, input=texts[i : i + self.batch_size]
            )
            out.extend(d.embedding for d in resp.data)
        return out


def get_embedder() -> Embedder:
    if settings.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAIEmbedder(
        settings.embedding_model, settings.embedding_dim, settings.openai_api_key.get_secret_value()
    )
