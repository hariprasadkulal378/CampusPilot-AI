from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.agents.multilingual import (
    UnsupportedLanguage,
    multilingual_communication_agent,
)
from app.api.dependencies import get_current_user, require_roles
from app.api.schemas.multilingual import (
    LanguageDetectionRequest,
    LanguageDetectionResponse,
    LanguagePreferenceRequest,
    LanguagePreferenceResponse,
    TranslationRequest,
    TranslationResponse,
)
from app.core.database import get_db
from app.models.user import User, UserRole
from app.services.academic_ai import (
    AcademicAIConfigurationError,
    AcademicAIProviderError,
    AcademicAIRateLimitError,
)

router = APIRouter(prefix="/api/multilingual", tags=["multilingual communication"])
AuthenticatedUser = Annotated[User, Depends(get_current_user)]
StudentUser = Annotated[User, Depends(require_roles(UserRole.STUDENT))]


@router.post(
    "/detect",
    response_model=LanguageDetectionResponse,
    summary="Detect whether text is English, Kannada, Hindi, or unsupported",
)
def detect_language(
    request: LanguageDetectionRequest,
    _current_user: AuthenticatedUser,
) -> LanguageDetectionResponse:
    try:
        return multilingual_communication_agent.detect_language(request.text)
    except AcademicAIConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None
    except AcademicAIRateLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
        ) from None
    except AcademicAIProviderError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from None


@router.post(
    "/translate",
    response_model=TranslationResponse,
    summary="Translate text between English, Kannada, and Hindi",
)
def translate_text(
    request: TranslationRequest,
    _current_user: AuthenticatedUser,
) -> TranslationResponse:
    try:
        return multilingual_communication_agent.translate_text(
            request.text,
            request.target_language,
        )
    except UnsupportedLanguage:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Text language is unsupported; use English, Kannada, or Hindi",
        ) from None
    except AcademicAIConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None
    except AcademicAIRateLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
        ) from None
    except AcademicAIProviderError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from None


@router.get(
    "/preference",
    response_model=LanguagePreferenceResponse,
    summary="Get the authenticated student's preferred language",
)
def get_language_preference(
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> LanguagePreferenceResponse:
    return multilingual_communication_agent.get_preference(db, current_user.id)


@router.put(
    "/preference",
    response_model=LanguagePreferenceResponse,
    summary="Set the authenticated student's preferred language",
)
def set_language_preference(
    request: LanguagePreferenceRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> LanguagePreferenceResponse:
    return multilingual_communication_agent.set_preference(
        db,
        current_user.id,
        request.preferred_language,
    )
