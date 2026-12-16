from collections.abc import Mapping, Sequence

from groq import AsyncGroq

from app.core.config import settings


async def generate_text(prompt: str, *, system_prompt: str | None = None) -> str:
    """Send a prompt to the configured Groq model and return its text response.

    Import this helper from any router or service that needs AI generated text.
    Groq credentials and model parameters are read from the ``LLM_*`` settings.
    """
    if not settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY is not configured")
    if not prompt.strip():
        raise ValueError("prompt must not be empty")
    if len(prompt) > settings.llm_max_question_length:
        raise ValueError(
            f"prompt must be at most {settings.llm_max_question_length} characters"
        )

    messages = [
        {"role": "system", "content": system_prompt or settings.llm_system_prompt},
        {"role": "user", "content": prompt},
    ]

    async with AsyncGroq(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
    ) as client:
        completion = await client.chat.completions.create(
            messages=messages,
            model=settings.llm_model,
            max_tokens=settings.llm_max_tokens,
            reasoning_effort=settings.llm_reasoning_effort,
        )

    response = completion.choices[0].message.content
    if response is None:
        raise RuntimeError("Groq returned an empty response")
    return response


async def chat_completion(
    messages: Sequence[Mapping[str, str]],
    *,
    max_tokens: int | None = None,
) -> str:
    """Send chat history to Groq; each message should have a ``role`` and ``content``."""
    if not settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY is not configured")
    if not messages:
        raise ValueError("messages must not be empty")

    async with AsyncGroq(
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
    ) as client:
        completion = await client.chat.completions.create(
            messages=[dict(message) for message in messages],
            model=settings.llm_model,
            max_tokens=max_tokens or settings.llm_max_tokens,
            reasoning_effort=settings.llm_reasoning_effort,
        )

    response = completion.choices[0].message.content
    if response is None:
        raise RuntimeError("Groq returned an empty response")
    return response
