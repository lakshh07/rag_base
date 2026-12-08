from functools import lru_cache
from typing import Protocol

from openai import OpenAI

from app.core.config import settings


class LLM(Protocol):
    def complete(self, system: str, user: str) -> str: ...


class OpenAIChat:
    def __init__(self, model: str, api_key: str, max_tokens: int) -> None:
        self.model, self.max_tokens = model, max_tokens
        self._client = OpenAI(api_key=api_key, max_retries=3)

    def complete(self, system: str, user: str) -> str:
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            max_completion_tokens=self.max_tokens,
            temperature=0,
        )
        return resp.choices[0].message.content or ""


@lru_cache
def get_llm() -> LLM:
    if settings.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAIChat(
        settings.llm_model, settings.openai_api_key.get_secret_value(), settings.llm_max_tokens
    )
