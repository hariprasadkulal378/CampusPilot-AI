from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.schemas.academic import AcademicAnswerResponse


class SupportedLanguage(str, Enum):
    ENGLISH = "en"
    KANNADA = "kn"
    HINDI = "hi"


class DetectedLanguage(str, Enum):
    ENGLISH = "en"
    KANNADA = "kn"
    HINDI = "hi"
    OTHER = "other"


class LanguageDetectionResponse(BaseModel):
    detected_language: DetectedLanguage
    supported_language: SupportedLanguage | None
    supported: bool
    message: str | None = None


class LanguageDetectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=5000)

    @field_validator("text")
    @classmethod
    def text_must_not_be_blank(cls, text: str) -> str:
        normalized_text = text.strip()
        if not normalized_text:
            raise ValueError("Text must contain at least one non-whitespace character")
        return normalized_text


class TranslationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=5000)
    target_language: SupportedLanguage

    @field_validator("text")
    @classmethod
    def text_must_not_be_blank(cls, text: str) -> str:
        normalized_text = text.strip()
        if not normalized_text:
            raise ValueError("Text must contain at least one non-whitespace character")
        return normalized_text


class TranslationResponse(BaseModel):
    translated_text: str
    source_language: SupportedLanguage
    target_language: SupportedLanguage


class LanguagePreferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferred_language: SupportedLanguage


class LanguagePreferenceResponse(BaseModel):
    preferred_language: SupportedLanguage


class MultilingualAcademicAnswerResponse(AcademicAnswerResponse):
    detected_language: SupportedLanguage
    response_language: SupportedLanguage
