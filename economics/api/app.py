"""Application factory for the independently runnable Economics API."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from economics.corpus.config import DEFAULT_DOWNLOAD_ROOT
from economics.corpus.repository import CorpusRepository
from economics.grading.service import GradingService
from economics.persistence import MarkingRunStore

from .routes import ResolveApiError, router
from .schemas import ErrorPayload, ErrorResponse


DEFAULT_SOURCE_DB_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "economics.sqlite3"
)
DEFAULT_RUN_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "economics.db"
DEFAULT_DB_PATH = DEFAULT_SOURCE_DB_PATH
MAX_REQUEST_BODY_BYTES = 128 * 1024


def _default_repository() -> CorpusRepository:
    return CorpusRepository(
        DEFAULT_SOURCE_DB_PATH,
        corpus_root=DEFAULT_DOWNLOAD_ROOT,
    )


def _default_run_store() -> MarkingRunStore:
    return MarkingRunStore(DEFAULT_RUN_DB_PATH)


def _json_error(response: ErrorResponse, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=response.model_dump(mode="json", by_alias=True),
    )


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
    grading_service: GradingService | None = None,
    run_store: MarkingRunStore | None = None,
) -> FastAPI:
    """Create an isolated app with optional deterministic repository injection."""

    application = FastAPI(
        title="A-Level Economics Assistant API",
        version="1.0.0",
        description=(
            "Standalone Economics API. Deployments must retain the 128 KiB "
            "request-body limit enforced when Content-Length is supplied."
        ),
    )
    application.state.economics_repository = repository
    application.state.economics_repository_factory = _default_repository
    application.state.economics_grading_service = grading_service
    application.state.economics_run_store = run_store
    application.state.economics_run_store_factory = _default_run_store

    @application.middleware("http")
    async def reject_oversized_content_length(
        request: Request,
        call_next,
    ):
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError:
                response = ErrorResponse(
                    error=ErrorPayload(
                        code="invalid_input",
                        message="The Content-Length header is invalid.",
                        details={"fields": ["contentLength"]},
                    )
                )
                return _json_error(response, 400)
            if declared_size < 0:
                response = ErrorResponse(
                    error=ErrorPayload(
                        code="invalid_input",
                        message="The Content-Length header is invalid.",
                        details={"fields": ["contentLength"]},
                    )
                )
                return _json_error(response, 400)
            if declared_size > MAX_REQUEST_BODY_BYTES:
                response = ErrorResponse(
                    error=ErrorPayload(
                        code="request_too_large",
                        message="The request body exceeds the 128 KiB limit.",
                        details={},
                    )
                )
                return _json_error(response, 413)
        return await call_next(request)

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
    "app",
    "create_app",
]
