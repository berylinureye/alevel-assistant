from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi import Request

from economics.api.app import (
    MAX_REQUEST_BODY_BYTES,
    MAX_REQUEST_BODY_MESSAGES,
    create_app,
)


def _post_raw_body(
    chunks: Sequence[bytes],
    *,
    headers: Sequence[tuple[bytes, bytes]] = (),
) -> tuple[int, dict[str, Any]]:
    application = create_app()

    @application.post("/body-limit-probe")
    async def body_limit_probe(request: Request) -> dict[str, int]:
        body = await request.body()
        return {"size": len(body)}

    request_messages = [
        {
            "type": "http.request",
            "body": chunk,
            "more_body": index < len(chunks) - 1,
        }
        for index, chunk in enumerate(chunks)
    ]
    response_messages: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        if request_messages:
            return request_messages.pop(0)
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        response_messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/body-limit-probe",
        "raw_path": b"/body-limit-probe",
        "query_string": b"",
        "root_path": "",
        "headers": list(headers),
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
    }

    asyncio.run(application(scope, receive, send))

    start = next(
        message
        for message in response_messages
        if message["type"] == "http.response.start"
    )
    body = b"".join(
        message.get("body", b"")
        for message in response_messages
        if message["type"] == "http.response.body"
    )
    return start["status"], json.loads(body)


def _oversized_error() -> dict[str, Any]:
    return {
        "error": {
            "code": "request_too_large",
            "message": "The request body exceeds the 128 KiB limit.",
            "details": {},
        }
    }


def test_actual_body_limit_rejects_request_without_content_length() -> None:
    status, payload = _post_raw_body((b"x" * (MAX_REQUEST_BODY_BYTES + 1),))

    assert status == 413
    assert payload == _oversized_error()


def test_actual_body_limit_rejects_chunked_request() -> None:
    status, payload = _post_raw_body(
        (b"x" * 64_000, b"y" * (MAX_REQUEST_BODY_BYTES - 63_999)),
        headers=((b"transfer-encoding", b"chunked"),),
    )

    assert status == 413
    assert payload == _oversized_error()


def test_actual_body_limit_rejects_forged_smaller_content_length() -> None:
    status, payload = _post_raw_body(
        (b"x" * (MAX_REQUEST_BODY_BYTES + 1),),
        headers=((b"content-length", b"1"),),
    )

    assert status == 413
    assert payload == _oversized_error()


def test_actual_body_limit_allows_exact_maximum_without_content_length() -> None:
    status, payload = _post_raw_body(
        (b"x" * 64_000, b"y" * (MAX_REQUEST_BODY_BYTES - 64_000)),
    )

    assert status == 200
    assert payload == {"size": MAX_REQUEST_BODY_BYTES}


def test_body_limit_rejects_unbounded_zero_byte_message_amplification() -> None:
    status, payload = _post_raw_body(
        tuple(b"" for _ in range(MAX_REQUEST_BODY_MESSAGES + 1)),
    )

    assert status == 413
    assert payload == _oversized_error()


def test_body_limit_allows_the_bounded_message_count() -> None:
    status, payload = _post_raw_body(
        tuple(b"" for _ in range(MAX_REQUEST_BODY_MESSAGES)),
    )

    assert status == 200
    assert payload == {"size": 0}


@pytest.mark.parametrize(
    "content_length",
    (b"not-a-number", b"-1", b"+1", b" 1", b"1_0"),
)
def test_invalid_content_length_remains_a_structured_400(
    content_length: bytes,
) -> None:
    status, payload = _post_raw_body(
        (b"x",),
        headers=((b"content-length", content_length),),
    )

    assert status == 400
    assert payload == {
        "error": {
            "code": "invalid_input",
            "message": "The Content-Length header is invalid.",
            "details": {"fields": ["contentLength"]},
        }
    }
