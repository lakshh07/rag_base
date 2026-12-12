from collections.abc import Iterator
from functools import lru_cache
from typing import Protocol

from openai import OpenAI

from app.core.config import settings
from app.providers.usage import TokenUsage


class LLM(Protocol):
    model: str

    def stream(self, system: str, user: str, usage: TokenUsage | None = None) -> Iterator[str]:
        """Yield the answer piece by piece. `usage` is filled in when the stream ends."""
        ...


class OpenAIChat:
    def __init__(self, model: str, api_key: str, max_tokens: int) -> None:
        self.model, self.max_tokens = model, max_tokens
        self._client = OpenAI(api_key=api_key, max_retries=3)

    def stream(self, system: str, user: str, usage: TokenUsage | None = None) -> Iterator[str]:
        events = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            max_completion_tokens=self.max_tokens,
            temperature=0,
            stream=True,
            stream_options={"include_usage": True},  # token counts arrive in the last event
        )
        for event in events:
            if event.choices and (text := event.choices[0].delta.content):
                yield text
            if event.usage is not None and usage is not None:
                usage.input_tokens += event.usage.prompt_tokens
                usage.output_tokens += event.usage.completion_tokens


@lru_cache
def get_llm() -> LLM:
    if settings.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is not set")
    return OpenAIChat(
        settings.llm_model, settings.openai_api_key.get_secret_value(), settings.llm_max_tokens
    )
