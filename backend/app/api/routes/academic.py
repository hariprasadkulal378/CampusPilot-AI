from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.agents.academic import (
    EmbeddingModelMismatch,
    InvalidQuizSubmission,
    NoRelevantStudyMaterial,
    QuizNotFound,
    StudyMaterialNotFound,
    academic_assistance_agent,
)
from app.agents.multilingual import (
    UnsupportedLanguage,
    multilingual_communication_agent,
)
from app.api.dependencies import get_current_user, require_roles
from app.api.schemas.academic import (
    AcademicQuestionRequest,
    QuizAttemptResponse,
    QuizGenerationRequest,
    QuizResponse,
    QuizSubmissionRequest,
    StudyMaterialResponse,
)
from app.api.schemas.multilingual import MultilingualAcademicAnswerResponse
from app.core.config import get_settings
from app.core.database import get_db
from app.models.user import User, UserRole
from app.repositories.academic_vectors import AcademicVectorStoreError
from app.services.academic_ai import (
    AcademicAIConfigurationError,
    AcademicAIProviderError,
    AcademicAIRateLimitError,
)
from app.services.academic_documents import (
    InvalidStudyPdf,
    StudyPdfHasNoText,
    StudyPdfPageLimitExceeded,
)

router = APIRouter(prefix="/api/academic", tags=["academic assistance"])
StaffUser = Annotated[
    User,
    Depends(require_roles(UserRole.FACULTY, UserRole.ADMIN)),
]
StudentUser = Annotated[User, Depends(require_roles(UserRole.STUDENT))]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]


@router.post(
    "/materials",
    response_model=StudyMaterialResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload, extract, chunk, and index a PDF study material",
)
def upload_study_material(
    current_user: StaffUser,
    file: Annotated[UploadFile, File(description="PDF study material, up to the configured size limit")],
    db: Session = Depends(get_db),
) -> StudyMaterialResponse:
    settings = get_settings()
    filename = file.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF files are accepted",
        )
    media_type = (file.content_type or "").split(";", maxsplit=1)[0].strip().lower()
    if media_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Upload must use the application/pdf media type",
        )

    content = file.file.read(settings.academic_max_pdf_bytes + 1)
    if len(content) > settings.academic_max_pdf_bytes:
        raise HTTPException(
            status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            detail=f"PDF exceeds the {settings.academic_max_pdf_bytes}-byte upload limit",
        )
    if b"%PDF-" not in content[:1024]:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="The uploaded file does not have a valid PDF signature",
        )

    safe_filename = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1].strip()
    if not safe_filename or len(safe_filename) > 255:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="PDF filename must contain at most 255 characters",
        )
    try:
        return academic_assistance_agent.upload_material(
            db,
            safe_filename,
            content,
            current_user.id,
        )
    except InvalidStudyPdf:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The PDF is invalid or encrypted",
        ) from None
    except StudyPdfPageLimitExceeded:
        raise HTTPException(
            status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            detail=f"PDF exceeds the {settings.academic_max_pdf_pages}-page limit",
        ) from None
    except StudyPdfHasNoText:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="PDF contains no extractable text; scanned-image OCR is not supported",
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
    except AcademicVectorStoreError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None


@router.get(
    "/materials",
    response_model=list[StudyMaterialResponse],
    summary="List study materials available to the authenticated user",
)
def list_study_materials(
    _current_user: AuthenticatedUser,
    db: Session = Depends(get_db),
) -> list[StudyMaterialResponse]:
    return academic_assistance_agent.list_materials(db)


@router.post(
    "/questions",
    response_model=MultilingualAcademicAnswerResponse,
    summary="Answer a student question in their preferred language using retrieved study materials",
)
def answer_academic_question(
    request: AcademicQuestionRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> MultilingualAcademicAnswerResponse:
    try:
        return multilingual_communication_agent.answer_academic_question(
            db,
            current_user.id,
            request,
        )
    except UnsupportedLanguage:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Question language is unsupported; ask in English, Kannada, or Hindi",
        ) from None
    except StudyMaterialNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more requested study materials were not found",
        ) from None
    except NoRelevantStudyMaterial:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No relevant content was found in the uploaded study materials",
        ) from None
    except EmbeddingModelMismatch:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Study materials use a different embedding model; re-index them with the configured model",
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
    except AcademicVectorStoreError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None


@router.post(
    "/quizzes",
    response_model=QuizResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a practice multiple-choice quiz from a study material",
)
def create_practice_quiz(
    request: QuizGenerationRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> QuizResponse:
    try:
        return academic_assistance_agent.create_quiz(db, current_user.id, request)
    except StudyMaterialNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Study material was not found",
        ) from None
    except NoRelevantStudyMaterial:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No indexed study-material content is available for this quiz",
        ) from None
    except EmbeddingModelMismatch:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Study material uses a different embedding model; re-index it with the configured model",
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
    except AcademicVectorStoreError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None


@router.get(
    "/quizzes/{quiz_id}",
    response_model=QuizResponse,
    summary="Retrieve the authenticated student's quiz without its answer key",
)
def get_practice_quiz(
    quiz_id: int,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> QuizResponse:
    try:
        return academic_assistance_agent.get_quiz(db, quiz_id, current_user.id)
    except QuizNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quiz was not found",
        ) from None
    except StudyMaterialNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Study material was not found",
        ) from None


@router.post(
    "/quizzes/{quiz_id}/submit",
    response_model=QuizAttemptResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit quiz answers and receive a scored attempt",
)
def submit_practice_quiz(
    quiz_id: int,
    request: QuizSubmissionRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> QuizAttemptResponse:
    try:
        return academic_assistance_agent.submit_quiz(
            db,
            quiz_id,
            current_user.id,
            request,
        )
    except QuizNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quiz was not found",
        ) from None
    except InvalidQuizSubmission:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Submission contains question IDs that do not belong to this quiz",
        ) from None
