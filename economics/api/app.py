"""Application factory for the independently runnable Economics API."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from economics.corpus.config import DEFAULT_DOWNLOAD_ROOT
from economics.corpus.repository import CorpusRepository

from .routes import ResolveApiError, router
from .schemas import ErrorPayload, ErrorResponse


DEFAULT_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "economics.sqlite3"


def _default_repository() -> CorpusRepository:
    return CorpusRepository(
        DEFAULT_DB_PATH,
        corpus_root=DEFAULT_DOWNLOAD_ROOT,
    )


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
        "question_number": "questionNumber",
    }
    fields: list[str] = []
    for error in exc.errors():
        location = error.get("loc", ())
        field = aliases.get(location[-1]) if location else None
        if field is not None and field not in fields:
            fields.append(field)
    response = ErrorResponse(
        error=ErrorPayload(
            code="invalid_input",
            message="Invalid request query parameters.",
            details={"fields": fields or ["query"]},
        )
    )
    return _json_error(response, 400)


def create_app(repository: Optional[CorpusRepository] = None) -> FastAPI:
    """Create an isolated app with optional deterministic repository injection."""

    application = FastAPI(
        title="A-Level Economics Assistant API",
        version="1.0.0",
    )
    application.state.economics_repository = repository
    application.state.economics_repository_factory = _default_repository
    application.add_exception_handler(ResolveApiError, _resolve_error_handler)
    application.add_exception_handler(
        RequestValidationError,
        _validation_error_handler,
    )
    application.include_router(router)
    return application


app = create_app()
