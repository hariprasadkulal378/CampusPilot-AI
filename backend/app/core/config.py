from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database_url: str = "sqlite:///./campuspilot.db"
    jwt_secret_key: SecretStr = Field(min_length=32)
    access_token_expire_minutes: int = Field(default=30, gt=0)
    academic_ai_provider: str = "openai"
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    openai_chat_model: str = "gpt-4o-mini"
    gemini_api_key: SecretStr | None = None
    gemini_chat_model: str = "gemini-3.8-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    academic_vector_store_path: Path = Path("data/chroma")
    academic_max_pdf_bytes: int = Field(default=10 * 1024 * 1024, gt=0, le=25 * 1024 * 1024)
    academic_max_pdf_pages: int = Field(default=500, gt=0, le=2000)
    academic_chunk_size: int = Field(default=1000, ge=300, le=3000)
    academic_chunk_overlap: int = Field(default=150, ge=0, le=1000)
    academic_top_k: int = Field(default=5, ge=1, le=10)
    academic_max_cosine_distance: float = Field(default=1.0, ge=0, le=2)
    academic_quiz_context_chunks: int = Field(default=12, ge=1, le=30)

    @model_validator(mode="after")
    def validate_academic_chunk_overlap(self) -> "Settings":
        if self.academic_chunk_overlap >= self.academic_chunk_size:
            raise ValueError("Academic chunk overlap must be smaller than the chunk size")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
