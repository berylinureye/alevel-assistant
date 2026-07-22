"""Application factory for the independently runnable Economics API."""

from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from economics.corpus.config import DEFAULT_DOWNLOAD_ROOT
from economics.corpus.repository import CorpusRepository
from economics.grading.service import GradingService
from economics.grading.openai_client import openai_client_from_environment
from economics.persistence import MarkingRunStore

from .routes import ResolveApiError, router
from .schemas import ErrorPayload, ErrorResponse


DEFAULT_SOURCE_DB_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "economics.sqlite3"
)
DEFAULT_RUN_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "economics.db"
DEFAULT_DB_PATH = DEFAULT_SOURCE_DB_PATH
MAX_REQUEST_BODY_BYTES = 128 * 1024
MAX_REQUEST_BODY_MESSAGES = 1_024
_UNSET = object()
_REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def _default_repository() -> CorpusRepository:
    return CorpusRepository(
        DEFAULT_SOURCE_DB_PATH,
        corpus_root=DEFAULT_DOWNLOAD_ROOT,
    )


def _default_run_store() -> MarkingRunStore:
    return MarkingRunStore(DEFAULT_RUN_DB_PATH)


def _default_grading_service() -> GradingService | None:
    load_dotenv(_REPOSITORY_ROOT / ".env", override=False)
    client = openai_client_from_environment()
    return None if client is None else GradingService(client)


def _json_error(response: ErrorResponse, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=response.model_dump(mode="json", by_alias=True),
    )


def _invalid_content_length_response() -> JSONResponse:
    response = ErrorResponse(
        error=ErrorPayload(
            code="invalid_input",
            message="The Content-Length header is invalid.",
            details={"fields": ["contentLength"]},
        )
    )
    return _json_error(response, 400)


def _request_too_large_response() -> JSONResponse:
    response = ErrorResponse(
        error=ErrorPayload(
            code="request_too_large",
            message="The request body exceeds the 128 KiB limit.",
            details={},
        )
    )
    return _json_error(response, 413)


class RequestBodyLimitMiddleware:
    """Reject HTTP bodies whose received bytes exceed a fixed limit."""

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_lengths = [
            value
            for name, value in scope.get("headers", [])
            if name.lower() == b"content-length"
        ]
        if len(content_lengths) > 1:
            await _invalid_content_length_response()(scope, receive, send)
            return
        if content_lengths:
            raw_content_length = content_lengths[0]
            if not raw_content_length.isdigit():
                await _invalid_content_length_response()(scope, receive, send)
                return
            try:
                declared_size = int(raw_content_length)
            except ValueError:
                await _invalid_content_length_response()(scope, receive, send)
                return
            if declared_size > self.max_body_bytes:
                await _request_too_large_response()(scope, receive, send)
                return

        buffered_body = bytearray()
        request_message_count = 0
        completed = False
        terminal_message: Message | None = None
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                terminal_message = message
                break
            if message["type"] != "http.request":
                terminal_message = message
                break
            request_message_count += 1
            if request_message_count > MAX_REQUEST_BODY_MESSAGES:
                await _request_too_large_response()(scope, receive, send)
                return
            chunk = message.get("body", b"")
            if len(buffered_body) + len(chunk) > self.max_body_bytes:
                await _request_too_large_response()(scope, receive, send)
                return
            buffered_body.extend(chunk)
            if not message.get("more_body", False):
                completed = True
                break

        replay_messages: list[Message] = []
        if request_message_count or completed:
            replay_messages.append(
                {
                    "type": "http.request",
                    "body": bytes(buffered_body),
                    "more_body": not completed,
                }
            )
        if terminal_message is not None:
            replay_messages.append(terminal_message)
        next_message = 0

        async def replay_receive() -> Message:
            nonlocal next_message
            if next_message < len(replay_messages):
                message = replay_messages[next_message]
                next_message += 1
                return message
            return {"type": "http.disconnect"}

        await self.app(scope, replay_receive, send)


async def _resolve_error_handler(
    _request: Request,
    exc: ResolveApiError,
) -> JSONResponse:
    return _json_error(exc.response, exc.status_code)


async def _validation_error_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    aliases = {
        "paper_code": "paperCode",
        "paperCode": "paperCode",
        "question_number": "questionNumber",
        "questionNumber": "questionNumber",
        "essay_text": "essayText",
        "essayText": "essayText",
        "strategy_version": "strategyVersion",
        "strategyVersion": "strategyVersion",
        "source_confirmation": "sourceConfirmation",
        "sourceConfirmation": "sourceConfirmation",
        "source_snapshot": "sourceSnapshot",
        "sourceSnapshot": "sourceSnapshot",
        "paper_canonical": "paperCanonical",
        "paperCanonical": "paperCanonical",
        "qp_sha256": "qpSha256",
        "qpSha256": "qpSha256",
        "ms_sha256": "msSha256",
        "msSha256": "msSha256",
        "question_paper_pages": "questionPaperPages",
        "questionPaperPages": "questionPaperPages",
        "mark_scheme_pages": "markSchemePages",
        "markSchemePages": "markSchemePages",
        "parser_version": "parserVersion",
        "parserVersion": "parserVersion",
        "confidence": "confidence",
        "verification_status": "verificationStatus",
        "verificationStatus": "verificationStatus",
        "source_fingerprint": "sourceFingerprint",
        "sourceFingerprint": "sourceFingerprint",
        "ocr_status": "ocrStatus",
        "ocrStatus": "ocrStatus",
        "teacher_mark": "teacherMark",
        "teacherMark": "teacherMark",
        "reason": "reason",
    }
    fields: list[str] = []
    locations: set[str] = set()
    for error in exc.errors():
        location = error.get("loc", ())
        root = location[0] if location else None
        if root in {"body", "query", "path"}:
            locations.add(root)
        field = aliases.get(location[-1]) if location else None
        safe_field = field
        if safe_field is None:
            safe_field = root if root in {"body", "path"} else "query"
        if safe_field not in fields:
            fields.append(safe_field)
    if locations == {"query"}:
        message = "Invalid request query parameters."
    elif locations == {"body"}:
        message = "Invalid request body."
    elif locations == {"path"}:
        message = "Invalid request path parameters."
    else:
        message = "Invalid request input."
    response = ErrorResponse(
        error=ErrorPayload(
            code="invalid_input",
            message=message,
            details={"fields": fields or ["body"]},
        )
    )
    return _json_error(response, 400)


def create_app(
    repository: CorpusRepository | None = None,
    grading_service: GradingService | None | object = _UNSET,
    run_store: MarkingRunStore | None = None,
) -> FastAPI:
    """Create an isolated app with optional deterministic repository injection."""

    configured_grading_service = (
        _default_grading_service() if grading_service is _UNSET else grading_service
    )

    application = FastAPI(
        title="A-Level Economics Assistant API",
        version="1.0.0",
        description=(
            "Standalone Economics API. Deployments must retain the 128 KiB "
            "request-body limit enforced on the bytes actually received."
        ),
    )
    application.state.economics_repository = repository
    application.state.economics_repository_factory = _default_repository
    application.state.economics_grading_service = configured_grading_service
    application.state.economics_run_store = run_store
    application.state.economics_run_store_factory = _default_run_store

    application.add_middleware(
        RequestBodyLimitMiddleware,
        max_body_bytes=MAX_REQUEST_BODY_BYTES,
    )

    application.add_exception_handler(ResolveApiError, _resolve_error_handler)
    application.add_exception_handler(
        RequestValidationError,
        _validation_error_handler,
    )
    application.include_router(router)

    def openapi_without_framework_422():
        if application.openapi_schema is not None:
            return application.openapi_schema
        schema = get_openapi(
            title=application.title,
            version=application.version,
            description=application.description,
            routes=application.routes,
        )
        for path_item in schema.get("paths", {}).values():
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                responses = operation.get("responses")
                if not isinstance(responses, dict):
                    continue
                validation_response = responses.get("422")
                if not isinstance(validation_response, dict):
                    continue
                validation_schema = (
                    validation_response.get("content", {})
                    .get("application/json", {})
                    .get("schema")
                )
                if validation_schema == {
                    "$ref": "#/components/schemas/HTTPValidationError"
                }:
                    responses.pop("422")

        component_schemas = schema.get("components", {}).get("schemas", {})
        if isinstance(component_schemas, dict):
            component_schemas.pop("HTTPValidationError", None)
            component_schemas.pop("ValidationError", None)
        application.openapi_schema = schema
        return schema

    application.openapi = openapi_without_framework_422
    return application


app = create_app()


__all__ = [
    "DEFAULT_DB_PATH",
    "DEFAULT_RUN_DB_PATH",
    "DEFAULT_SOURCE_DB_PATH",
    "MAX_REQUEST_BODY_BYTES",
    "MAX_REQUEST_BODY_MESSAGES",
    "RequestBodyLimitMiddleware",
    "app",
    "create_app",
]
