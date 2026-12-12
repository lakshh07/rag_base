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


def collection_prefix(tenant_id: uuid.UUID, collection_id: uuid.UUID) -> str:
    return f"{tenant_id}/{collection_id}/"


def document_prefix(tenant_id: uuid.UUID, collection_id: uuid.UUID, document_id: uuid.UUID) -> str:
    # No trailing slash: also matches keys from before versioning ("<doc>" instead of "<doc>/v1").
    return f"{collection_prefix(tenant_id, collection_id)}{document_id}"


def build_key(
    tenant_id: uuid.UUID, collection_id: uuid.UUID, document_id: uuid.UUID, version: int
) -> str:
    # Never put the user's filename in the key (path tricks); tenant prefix keeps data separated.
    # One object per version: a replace never overwrites the file an old job may still read.
    return f"{document_prefix(tenant_id, collection_id, document_id)}/v{version}"


def put_object(key: str, data: bytes, content_type: str) -> None:
    _client().put_object(Bucket=settings.s3_bucket, Key=key, Body=data, ContentType=content_type)


def get_object(key: str) -> bytes:
    return _client().get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read()


def delete_object(key: str) -> None:
    _client().delete_object(Bucket=settings.s3_bucket, Key=key)


def delete_prefix(prefix: str) -> None:
    """Delete every object under a prefix (e.g. a whole collection)."""
    bucket = settings.s3_bucket
    for page in _client().get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if keys:  # max 1000 per page = max 1000 per delete_objects call
            _client().delete_objects(Bucket=bucket, Delete={"Objects": keys, "Quiet": True})
