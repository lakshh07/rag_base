from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ._core import (
    DEFAULT_BASE_URL,
    DEFAULT_TIMEOUT,
    FileInput,
    aiter_events,
    make_headers,
    meta_form,
    prepare_file,
    query_body,
    raise_for_response,
)
from .errors import DocumentFailedError, WaitTimeoutError
from .models import (
    Collection,
    CollectionConfig,
    Document,
    QueryResult,
    StreamEvent,
    Usage,
)


class _Resource:
    def __init__(self, client: AsyncRagBase) -> None:
        self._c = client


class Collections(_Resource):
    async def create(
        self,
        name: str,
        *,
        description: str | None = None,
        config: CollectionConfig | dict[str, Any] | None = None,
    ) -> Collection:
        body: dict[str, Any] = {"name": name, "description": description}
        if config is not None:
            body["config"] = config.model_dump() if isinstance(config, CollectionConfig) else config
        return Collection.model_validate(await self._c._json("POST", "/v1/collections", json=body))

    async def list(self) -> list[Collection]:
        return [Collection.model_validate(c) for c in await self._c._json("GET", "/v1/collections")]

    async def get(self, collection_id: str) -> Collection:
        return Collection.model_validate(
            await self._c._json("GET", f"/v1/collections/{collection_id}")
        )

    async def update(
        self,
        collection_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        config: CollectionConfig | dict[str, Any] | None = None,
    ) -> Collection:
        """Only the fields you pass change. `config` replaces the whole retrieval config."""
        body: dict[str, Any] = {}
        if name is not None:
            body["name"] = name
        if description is not None:
            body["description"] = description
        if config is not None:
            body["config"] = config.model_dump() if isinstance(config, CollectionConfig) else config
        return Collection.model_validate(
            await self._c._json("PATCH", f"/v1/collections/{collection_id}", json=body)
        )

    async def delete(self, collection_id: str) -> None:
        await self._c._json("DELETE", f"/v1/collections/{collection_id}")


class Documents(_Resource):
    async def upload(
        self,
        collection_id: str,
        file: FileInput,
        *,
        filename: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Document:
        """Upload a file (path, bytes or file object). Ingestion runs in the background:
        use `wait_until_ready` to block until it's searchable."""
        name, data, ctype = prepare_file(file, filename)
        return Document.model_validate(
            await self._c._json(
                "POST",
                f"/v1/collections/{collection_id}/documents",
                files={"file": (name, data, ctype)},
                data=meta_form(metadata),
            )
        )

    async def get(self, document_id: str) -> Document:
        return Document.model_validate(await self._c._json("GET", f"/v1/documents/{document_id}"))

    async def replace(
        self,
        document_id: str,
        file: FileInput,
        *,
        filename: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> Document:
        """Upload a new version. Leave `metadata` out to keep the current metadata."""
        name, data, ctype = prepare_file(file, filename)
        return Document.model_validate(
            await self._c._json(
                "PUT",
                f"/v1/documents/{document_id}",
                files={"file": (name, data, ctype)},
                data=meta_form(metadata),
            )
        )

    async def delete(self, document_id: str) -> None:
        await self._c._json("DELETE", f"/v1/documents/{document_id}")

    async def wait_until_ready(
        self,
        document_id: str,
        *,
        timeout: float = 300.0,  # noqa: ASYNC109 - a polling deadline, not an I/O timeout
        poll_interval: float = 1.0,
    ) -> Document:
        """Poll until the document is `ready`. Raises DocumentFailedError / WaitTimeoutError."""
        deadline = time.monotonic() + timeout
        while True:
            doc = await self.get(document_id)
            if doc.status == "ready":
                return doc
            if doc.status == "failed":
                raise DocumentFailedError(doc.error or "Ingestion failed")
            if time.monotonic() >= deadline:
                raise WaitTimeoutError(
                    f"Document {document_id} still {doc.status!r} after {timeout}s"
                )
            await asyncio.sleep(poll_interval)


class AsyncRagBase:
    """Synchronous client.

    rb = AsyncRagBase(api_key="rb_...", base_url="http://localhost:8000")
    doc = rb.documents.upload(collection_id, "handbook.pdf")
    rb.documents.wait_until_ready(doc.id)
    print(rb.query(collection_id, "What is the PTO policy?").answer)
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers=make_headers(api_key),
            timeout=timeout,
            transport=transport,
        )
        self.collections = Collections(self)
        self.documents = Documents(self)

    # -- lifecycle ---------------------------------------------------------------------------
    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> AsyncRagBase:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    # -- transport ---------------------------------------------------------------------------
    async def _json(self, method: str, path: str, **kwargs: Any) -> Any:
        resp = await self._http.request(method, path, **kwargs)
        raise_for_response(resp)
        return resp.json() if resp.content else None

    # -- top-level API -----------------------------------------------------------------------
    async def query(
        self,
        collection_id: str,
        query: str,
        *,
        mode: str = "answer",
        top_k: int | None = None,
        rerank: bool | None = None,
        filters: dict[str, Any] | None = None,
    ) -> QueryResult:
        body = query_body(
            collection_id, query, mode=mode, top_k=top_k, rerank=rerank, filters=filters
        )
        return QueryResult.model_validate(await self._json("POST", "/v1/query", json=body))

    async def query_stream(
        self,
        collection_id: str,
        query: str,
        *,
        top_k: int | None = None,
        rerank: bool | None = None,
        filters: dict[str, Any] | None = None,
    ) -> AsyncIterator[StreamEvent]:
        """Stream an answer: yields SourcesEvent, then TokenEvent(s), then DoneEvent."""
        body = query_body(
            collection_id, query, mode="answer", top_k=top_k, rerank=rerank, filters=filters
        )
        async with self._http.stream("POST", "/v1/query/stream", json=body) as resp:
            if not resp.is_success:
                await resp.aread()
                raise_for_response(resp)
            async for ev in aiter_events(resp.aiter_lines()):
                yield ev

    async def usage(self) -> Usage:
        return Usage.model_validate(await self._json("GET", "/v1/usage"))
