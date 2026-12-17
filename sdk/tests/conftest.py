from collections.abc import Callable

import httpx
import pytest
from ragbase import AsyncRagBase, RagBase

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def make_client() -> Callable[[Handler], RagBase]:
    def make(handler: Handler) -> RagBase:
        return RagBase("rb_test", "http://test", transport=httpx.MockTransport(handler))

    return make


@pytest.fixture
def make_async_client() -> Callable[[Handler], AsyncRagBase]:
    def make(handler: Handler) -> AsyncRagBase:
        return AsyncRagBase("rb_test", "http://test", transport=httpx.MockTransport(handler))

    return make
