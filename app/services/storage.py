"""Thin boto3 wrapper. Sync on purpose: async code calls it via asyncio.to_thread."""

import uuid
from functools import lru_cache
from typing import Any

import boto3
from botocore.config import Config

from app.core.config import settings


@lru_cache
def _client() -> Any:
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key.get_secret_value(),
        region_name=settings.s3_region,
        config=Config(s3={"addressing_style": "path"}),  # needed for SeaweedFS
    )


def build_key(tenant_id: uuid.UUID, collection_id: uuid.UUID, document_id: uuid.UUID) -> str:
    # Never put the user's filename in the key (path tricks); tenant prefix keeps data separated.
    return f"{tenant_id}/{collection_id}/{document_id}"


def put_object(key: str, data: bytes, content_type: str) -> None:
    _client().put_object(Bucket=settings.s3_bucket, Key=key, Body=data, ContentType=content_type)


def get_object(key: str) -> bytes:
    return _client().get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read()


def delete_object(key: str) -> None:
    _client().delete_object(Bucket=settings.s3_bucket, Key=key)
