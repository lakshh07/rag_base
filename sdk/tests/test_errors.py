import httpx
import pytest
from ragbase import (
    AuthError,
    ConflictError,
    NotFoundError,
    QuotaExceededError,
    RagBase,
    RateLimitError,
    ServerError,
    ValidationError,
)

CASES = [
    (401, AuthError),
    (403, AuthError),
    (402, QuotaExceededError),
    (404, NotFoundError),
    (409, ConflictError),
    (422, ValidationError),
    (413, ValidationError),
    (500, ServerError),
    (503, ServerError),
]


@pytest.mark.parametrize(("status", "exc"), CASES)
def test_status_maps_to_error(make_client, status, exc):
    rb: RagBase = make_client(lambda r: httpx.Response(status, json={"detail": "nope"}))
    with pytest.raises(exc) as info:
        rb.usage()
    assert info.value.status_code == status
    assert "nope" in str(info.value)


def test_rate_limit_carries_retry_after(make_client):
    rb = make_client(
        lambda r: httpx.Response(429, json={"detail": "slow"}, headers={"Retry-After": "7"})
    )
    with pytest.raises(RateLimitError) as info:
        rb.usage()
    assert info.value.retry_after == 7.0


def test_validation_list_detail_is_stringified(make_client):
    rb = make_client(lambda r: httpx.Response(422, json={"detail": [{"msg": "bad"}]}))
    with pytest.raises(ValidationError, match="bad"):
        rb.usage()


def test_non_json_error_body(make_client):
    rb = make_client(lambda r: httpx.Response(502, text="Bad Gateway"))
    with pytest.raises(ServerError, match="Bad Gateway"):
        rb.usage()
