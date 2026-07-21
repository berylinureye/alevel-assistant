"""Official OpenAI Responses API adapter for Economics structured grading."""

from __future__ import annotations

import re
from typing import Any

from economics.grading.models import GradingStage, ResponseModel
from economics.grading.service import GradingModelOutputError


DEFAULT_ECONOMICS_OPENAI_MODEL = "gpt-5.6-luna"
DEFAULT_OPENAI_TIMEOUT_SECONDS = 60.0
_MODEL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$", re.ASCII)


class OpenAIStructuredModelClient:
    """Generate one strictly validated grading-stage response with OpenAI."""

    def __init__(
        self,
        client: Any,
        *,
        model: str = DEFAULT_ECONOMICS_OPENAI_MODEL,
        timeout_seconds: float = DEFAULT_OPENAI_TIMEOUT_SECONDS,
    ) -> None:
        if not isinstance(model, str) or _MODEL_ID.fullmatch(model) is None:
            raise ValueError("OpenAI model must be a safe non-empty identifier")
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not 0 < timeout_seconds <= 300
        ):
            raise ValueError("OpenAI timeout must be between 0 and 300 seconds")
        self._client = client
        self._model = model
        self._timeout_seconds = float(timeout_seconds)

    @property
    def model_version(self) -> str:
        return self._model

    def generate(
        self,
        stage: GradingStage,
        prompt: str,
        response_model: type[ResponseModel],
    ) -> object:
        response = self._client.responses.parse(
            model=self._model,
            input=prompt,
            text_format=response_model,
            store=False,
            timeout=self._timeout_seconds,
        )
        parsed = response.output_parsed
        if not isinstance(parsed, response_model):
            raise GradingModelOutputError(
                f"OpenAI returned no valid structured output for {stage}."
            )
        return parsed


__all__ = [
    "DEFAULT_ECONOMICS_OPENAI_MODEL",
    "DEFAULT_OPENAI_TIMEOUT_SECONDS",
    "OpenAIStructuredModelClient",
]
