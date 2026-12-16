from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = "development"
    app_name: str = "Event Ticket Booking"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = ""
    database_url: str = "postgresql://postgres:postgres@localhost:5432/event_booking"
    secret_key: str
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    booking_hold_minutes: int = 10
    payment_provider: str = "mock"

    # LLM (Groq exposes an OpenAI-compatible API)
    llm_api_key: str = ""
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "openai/gpt-oss-20b"
    llm_max_tokens: int = 1500
    llm_system_prompt: str = "You are a helpful assistant."
    llm_max_question_length: int = 4000
    llm_reasoning_effort: str = "low"
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 1

    # AI rate limiting
    ai_rate_limit_requests: int = 10
    ai_rate_limit_window_seconds: int = 60

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
