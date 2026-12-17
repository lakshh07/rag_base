"""Code shared by the sync and async clients: request prep and response parsing."""

from __future__ import annotations

import json
import mimetypes
from collections.abc import AsyncIterator, Iterator
from os import PathLike
from pathlib import Path
from typing import IO, Any

import httpx

from .errors import StreamError, error_for_response
from .models import DoneEvent, SourcesEvent, StreamEvent, TokenEvent

DEFAULT_BASE_URL = "http://localhost:8000"
DEFAULT_TIMEOUT = 60.0

FileInput = str | PathLike[str] | bytes | IO[bytes]


def make_headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}", "User-Agent": "ragbase-python/0.1.0"}


def _detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if detail is None:
        return resp.text or f"HTTP {resp.status_code}"
    if isinstance(detail, str):
        return detail
    return json.dumps(detail)  # FastAPI 422s send a list of problems


def raise_for_response(resp: httpx.Response) -> None:
    """Turn an error response into the matching SDK exception. No-op on 2xx."""
    if resp.is_success:
        return
    retry_after: float | None = None
    raw = resp.headers.get("Retry-After")
    if raw:
        try:
            retry_after = float(raw)
        except ValueError:
            pass
    raise error_for_response(resp.status_code, _detail(resp), retry_after)


def prepare_file(file: FileInput, filename: str | None) -> tuple[str, bytes, str]:
    """Return (filename, content, content_type) for a path, bytes or file object."""
    if isinstance(file, str | PathLike):
        path = Path(file)
        name, data = filename or path.name, path.read_bytes()
    elif isinstance(file, bytes):
        if not filename:
            raise ValueError("filename is required when passing raw bytes")
        name, data = filename, file
    else:
        raw_name = getattr(file, "name", None)
        name = filename or (Path(raw_name).name if isinstance(raw_name, str) else "")
        if not name:
            raise ValueError("filename is required for a file object without a name")
        data = file.read()
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return name, data, content_type


def query_body(
    collection_id: str,
    query: str,
    *,
    mode: str,
    top_k: int | None,
    rerank: bool | None,
    filters: dict[str, Any] | None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"collection_id": collection_id, "query": query, "mode": mode}
    if top_k is not None:
        body["top_k"] = top_k
    if rerank is not None:
        body["rerank"] = rerank
    if filters:
        body["filters"] = filters
    return body


def meta_form(metadata: dict[str, Any] | None) -> dict[str, str] | None:
    return {"metadata": json.dumps(metadata)} if metadata is not None else None


def parse_event(event: str, data: str) -> StreamEvent | None:
    """Turn one SSE event into a model. Unknown event names are skipped (forward compatible)."""
    if event == "sources":
        return SourcesEvent.model_validate_json(data)
    if event == "token":
        return TokenEvent.model_validate_json(data)
    if event == "done":
        return DoneEvent.model_validate_json(data)
    if event == "error":
        try:
            message = json.loads(data).get("detail", "Query failed")
        except (ValueError, AttributeError):
            message = data or "Query failed"
        raise StreamError(str(message))
    return None


class _SSEParser:
    """Feed it lines; it returns (event, data) whenever a blank line ends an event."""

    def __init__(self) -> None:
        self._event = "message"
        self._data: list[str] = []

    def feed(self, line: str) -> tuple[str, str] | None:
        if line == "":
            if not self._data:
                self._event = "message"
                return None
            out = (self._event, "\n".join(self._data))
            self._event, self._data = "message", []
            return out
        if line.startswith(":"):  # comment / keep-alive ping
            return None
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            self._event = value
        elif field == "data":
            self._data.append(value)
        return None


def iter_events(lines: Iterator[str]) -> Iterator[StreamEvent]:
    parser = _SSEParser()
    for line in lines:
        raw = parser.feed(line)
        if raw is not None and (ev := parse_event(*raw)) is not None:
            yield ev


async def aiter_events(lines: AsyncIterator[str]) -> AsyncIterator[StreamEvent]:
    parser = _SSEParser()
    async for line in lines:
        raw = parser.feed(line)
        if raw is not None and (ev := parse_event(*raw)) is not None:
            yield ev
