from fastapi import APIRouter, HTTPException
from openai import APIError, AsyncOpenAI
from pydantic import BaseModel, Field

from app.core.config import settings

router = APIRouter()


class PromptRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=20_000)


class PromptResponse(BaseModel):
    response: str


@router.post("/generate", response_model=PromptResponse)
async def generate_response(payload: PromptRequest) -> PromptResponse:
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured")
    try:
        async with AsyncOpenAI(api_key=settings.openai_api_key) as client:
            result = await client.responses.create(
                model=settings.openai_model, input=payload.prompt
            )
    except APIError as exc:
        raise HTTPException(status_code=502, detail="OpenAI request failed") from exc
    return PromptResponse(response=result.output_text)
