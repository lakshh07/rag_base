from typing import Protocol

from openai import OpenAI

from app.core.config import settings
from app.providers.usage import TokenUsage


class Embedder(Protocol):
    model: str
    dim: int

    def embed(self, texts: list[str], usage: TokenUsage | None = None) -> list[list[float]]:
        """Vectors for texts. If `usage` is given, adds the tokens billed to it."""
        ...


class OpenAIEmbedder:
    def __init__(self, model: str, dim: int, api_key: str, batch_size: int = 100) -> None:
        self.model, self.dim, self.batch_size = model, dim, batch_size
        self._client = OpenAI(api_key=api_key, max_retries=3)

    def embed(self, texts: list[str], usage: TokenUsage | None = None) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            resp = self._client.embeddings.create(
                model=self.model, input=texts[i : i + self.batch_size]
            )
            out.extend(d.embedding for d in resp.data)
            if usage is not None:
                usage.input_tokens += resp.usage.prompt_tokens
        return out


def get_embedder() -> Embedder:
    if settings.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAIEmbedder(
        settings.embedding_model, settings.embedding_dim, settings.openai_api_key.get_secret_value()
    )
