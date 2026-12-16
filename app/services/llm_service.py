import re
from functools import lru_cache
from typing import TypeVar

from openai import APITimeoutError, OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError

from app.core.config import settings
from app.core.errors import APIError

T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_RETRY_NOTE = (
    "\n\nYour previous reply could not be parsed as the required JSON. "
    "Return ONLY a valid JSON object that matches the schema. "
    "Do not wrap it in Markdown fences and do not add commentary."
)


@lru_cache(maxsize=1)
def _client() -> OpenAI:
    api_key = settings.llm_api_key.strip()
    if not api_key:
        raise APIError(
            503,
            "The AI service is not configured",
            code="llm_not_configured",
        )
    return OpenAI(
        api_key=api_key,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
    )


def _create_completion(*, system: str, user: str) -> str:
    client = _client()
    try:
        completion = client.chat.completions.create(
            model=settings.llm_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_completion_tokens=settings.llm_max_tokens,
            reasoning_effort=settings.llm_reasoning_effort,
        )
    except APITimeoutError as exc:
        raise APIError(
            502,
            "The AI service timed out. Please try again.",
            code="llm_timeout",
        ) from exc
    except OpenAIError as exc:
        raise APIError(
            502,
            "The AI service is temporarily unavailable. Please try again.",
            code="llm_unavailable",
        ) from exc

    content = completion.choices[0].message.content if completion.choices else None
    if not content or not content.strip():
        raise APIError(
            502,
            "The AI service returned an empty response. Please try again.",
            code="llm_empty_response",
        )
    return content


def _parse(raw: str, schema: type[T]) -> T | None:
    text = _FENCE.sub("", raw.strip())
    try:
        return schema.model_validate_json(text)
    except (ValidationError, ValueError):
        return None


def generate_json(*, system: str, user: str, schema: type[T]) -> T:
    """Call the LLM and validate its JSON reply, retrying once when invalid."""
    parsed = _parse(_create_completion(system=system, user=user), schema)
    if parsed is not None:
        return parsed

    parsed = _parse(_create_completion(system=system + _RETRY_NOTE, user=user), schema)
    if parsed is not None:
        return parsed

    raise APIError(
        502,
        "The AI service returned an invalid response. Please try again.",
        code="llm_invalid_response",
    )
