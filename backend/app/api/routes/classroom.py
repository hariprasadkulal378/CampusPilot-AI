from http import HTTPStatus
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.agents.academic import (
    EmbeddingModelMismatch,
    NoRelevantStudyMaterial,
    StudyMaterialNotFound,
)
from app.agents.classroom import (
    ClassroomMaterialsNotAssigned,
    ClassroomCoordinatorNotConfigured,
    ClassroomQuizNotFound,
    ClassroomSessionAlreadyStarted,
    ClassroomSessionCompleted,
    ClassroomSessionNotActive,
    ClassroomSessionNotFound,
    ClassroomStudentNotEnrolled,
    ClassroomStudyMaterialNotFound,
    DepartmentNotificationNotFound,
    InvalidClassroomQuizSubmission,
    InvalidClassroomSchedule,
    autonomous_classroom_agent,
)
from app.agents.multilingual import UnsupportedLanguage
from app.api.dependencies import get_current_user, require_roles
from app.api.schemas.classroom import (
    ClassroomLessonRequest,
    ClassroomLessonResponse,
    ClassroomMaterialAssignmentRequest,
    ClassroomMaterialAssignmentResponse,
    ClassroomQuestionRequest,
    ClassroomQuizAttemptResponse,
    ClassroomQuizCreateRequest,
    ClassroomQuizListResponse,
    ClassroomQuizResponse,
    ClassroomQuizSubmissionRequest,
    ClassroomSessionCreateRequest,
    ClassroomSessionListResponse,
    ClassroomSessionReport,
    ClassroomSessionResponse,
    ClassroomSessionUpdateRequest,
    DepartmentNotificationListResponse,
    DepartmentNotificationResponse,
    NotificationReadResponse,
    SessionCompletionResponse,
)
from app.api.schemas.multilingual import MultilingualAcademicAnswerResponse
from app.core.database import get_db
from app.models.user import User, UserRole
from app.repositories.academic_vectors import AcademicVectorStoreError
from app.services.academic_ai import (
    AcademicAIConfigurationError,
    AcademicAIProviderError,
    AcademicAIRateLimitError,
)

router = APIRouter(prefix="/api/classroom", tags=["autonomous classroom"])
StaffUser = Annotated[
    User,
    Depends(require_roles(UserRole.FACULTY, UserRole.ADMIN)),
]
StudentUser = Annotated[User, Depends(require_roles(UserRole.STUDENT))]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]


def _raise_classroom_error(error: Exception) -> NoReturn:
    if isinstance(
        error,
        (
            ClassroomSessionNotFound,
            ClassroomQuizNotFound,
            ClassroomStudyMaterialNotFound,
            DepartmentNotificationNotFound,
        ),
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Classroom resource was not found",
        ) from None
    if isinstance(error, ClassroomStudentNotEnrolled):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student is not enrolled in this classroom session",
        ) from None
    if isinstance(error, ClassroomSessionNotActive):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Classroom session is outside its scheduled active period",
        ) from None
    if isinstance(error, ClassroomSessionCompleted):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Classroom session has already been completed",
        ) from None
    if isinstance(error, ClassroomSessionAlreadyStarted):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Study materials cannot be changed after the session starts",
        ) from None
    if isinstance(error, ClassroomMaterialsNotAssigned):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No approved study materials are assigned to this classroom session",
        ) from None
    if isinstance(error, InvalidClassroomSchedule):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="Scheduled end must be in the future",
        ) from None
    if isinstance(error, ClassroomCoordinatorNotConfigured):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No active Admin account is configured to receive coordinator notifications",
        ) from None
    if isinstance(error, InvalidClassroomQuizSubmission):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="Submission contains question IDs that do not belong to this quiz",
        ) from None
    raise error


def _raise_academic_error(error: Exception) -> NoReturn:
    if isinstance(error, StudyMaterialNotFound):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more assigned study materials were not found",
        ) from None
    if isinstance(error, NoRelevantStudyMaterial):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No relevant content was found in the session's assigned study materials",
        ) from None
    if isinstance(error, EmbeddingModelMismatch):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Assigned study material uses a different embedding model; re-index it with the configured model",
        ) from None
    if isinstance(error, AcademicAIConfigurationError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None
    if isinstance(error, AcademicAIRateLimitError):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
        ) from None
    if isinstance(error, AcademicAIProviderError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from None
    if isinstance(error, AcademicVectorStoreError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None
    raise error


@router.post(
    "/sessions",
    response_model=ClassroomSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a classroom session",
)
def create_session(
    request: ClassroomSessionCreateRequest,
    current_user: StaffUser,
    db: Session = Depends(get_db),
) -> ClassroomSessionResponse:
    try:
        return autonomous_classroom_agent.create_session(db, request, current_user.id)
    except InvalidClassroomSchedule as error:
        _raise_classroom_error(error)


@router.get(
    "/sessions",
    response_model=ClassroomSessionListResponse,
    summary="List classroom sessions available to the authenticated user",
)
def list_sessions(
    current_user: AuthenticatedUser,
    db: Session = Depends(get_db),
) -> ClassroomSessionListResponse:
    return ClassroomSessionListResponse(
        sessions=autonomous_classroom_agent.list_sessions(db, current_user)
    )


@router.get(
    "/sessions/{session_id}",
    response_model=ClassroomSessionResponse,
    summary="Get a classroom session",
)
def get_session(
    session_id: int,
    current_user: AuthenticatedUser,
    db: Session = Depends(get_db),
) -> ClassroomSessionResponse:
    try:
        return autonomous_classroom_agent.get_session(db, session_id, current_user)
    except (
        ClassroomSessionNotFound,
        ClassroomStudentNotEnrolled,
    ) as error:
        _raise_classroom_error(error)


@router.patch(
    "/sessions/{session_id}",
    response_model=ClassroomSessionResponse,
    summary="Update a classroom session before its start",
)
def update_session(
    session_id: int,
    request: ClassroomSessionUpdateRequest,
    _current_user: StaffUser,
    db: Session = Depends(get_db),
) -> ClassroomSessionResponse:
    try:
        return autonomous_classroom_agent.update_session(db, session_id, request)
    except (
        ClassroomSessionNotFound,
        ClassroomSessionAlreadyStarted,
        ClassroomSessionCompleted,
        InvalidClassroomSchedule,
    ) as error:
        _raise_classroom_error(error)


@router.post(
    "/sessions/{session_id}/materials",
    response_model=ClassroomMaterialAssignmentResponse,
    summary="Assign approved study materials to a classroom session",
)
def assign_materials(
    session_id: int,
    request: ClassroomMaterialAssignmentRequest,
    current_user: StaffUser,
    db: Session = Depends(get_db),
) -> ClassroomMaterialAssignmentResponse:
    try:
        return autonomous_classroom_agent.assign_materials(
            db,
            session_id,
            request.material_ids,
            current_user.id,
        )
    except (
        ClassroomSessionNotFound,
        ClassroomSessionAlreadyStarted,
        ClassroomSessionCompleted,
        ClassroomStudyMaterialNotFound,
    ) as error:
        _raise_classroom_error(error)


@router.post(
    "/sessions/{session_id}/lessons",
    response_model=ClassroomLessonResponse,
    summary="Present a structured, study-material-grounded lesson",
)
def present_lesson(
    session_id: int,
    request: ClassroomLessonRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> ClassroomLessonResponse:
    try:
        return autonomous_classroom_agent.present_lesson(
            db,
            session_id,
            current_user.id,
            request,
        )
    except UnsupportedLanguage:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="Topic language is unsupported; use English, Kannada, or Hindi",
        ) from None
    except (
        ClassroomSessionNotFound,
        ClassroomStudentNotEnrolled,
        ClassroomSessionNotActive,
        ClassroomSessionCompleted,
        ClassroomMaterialsNotAssigned,
    ) as error:
        _raise_classroom_error(error)
    except (
        StudyMaterialNotFound,
        NoRelevantStudyMaterial,
        EmbeddingModelMismatch,
        AcademicAIConfigurationError,
        AcademicAIProviderError,
        AcademicVectorStoreError,
    ) as error:
        _raise_academic_error(error)


@router.post(
    "/sessions/{session_id}/questions",
    response_model=MultilingualAcademicAnswerResponse,
    summary="Ask a question during an active classroom session",
)
def ask_question(
    session_id: int,
    request: ClassroomQuestionRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> MultilingualAcademicAnswerResponse:
    try:
        return autonomous_classroom_agent.ask_question(
            db,
            session_id,
            current_user.id,
            request,
        )
    except UnsupportedLanguage:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="Question language is unsupported; use English, Kannada, or Hindi",
        ) from None
    except (
        ClassroomSessionNotFound,
        ClassroomStudentNotEnrolled,
        ClassroomSessionNotActive,
        ClassroomSessionCompleted,
        ClassroomMaterialsNotAssigned,
    ) as error:
        _raise_classroom_error(error)
    except (
        StudyMaterialNotFound,
        NoRelevantStudyMaterial,
        EmbeddingModelMismatch,
        AcademicAIConfigurationError,
        AcademicAIProviderError,
        AcademicVectorStoreError,
    ) as error:
        _raise_academic_error(error)


@router.post(
    "/sessions/{session_id}/quizzes",
    response_model=ClassroomQuizResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate an interactive quiz from session materials",
)
def create_quiz(
    session_id: int,
    request: ClassroomQuizCreateRequest,
    current_user: StaffUser,
    db: Session = Depends(get_db),
) -> ClassroomQuizResponse:
    try:
        quiz = autonomous_classroom_agent.create_quiz(
            db,
            session_id,
            current_user.id,
            request,
        )
        return quiz
    except (
        ClassroomSessionNotFound,
        ClassroomSessionNotActive,
        ClassroomSessionCompleted,
        ClassroomMaterialsNotAssigned,
    ) as error:
        _raise_classroom_error(error)
    except (
        StudyMaterialNotFound,
        NoRelevantStudyMaterial,
        EmbeddingModelMismatch,
        AcademicAIConfigurationError,
        AcademicAIProviderError,
        AcademicVectorStoreError,
    ) as error:
        _raise_academic_error(error)


@router.get(
    "/sessions/{session_id}/quizzes",
    response_model=ClassroomQuizListResponse,
    summary="List classroom quizzes without answer keys",
)
def list_quizzes(
    session_id: int,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> ClassroomQuizListResponse:
    try:
        quizzes = autonomous_classroom_agent.list_quizzes(
            db,
            session_id,
            current_user.id,
        )
        return ClassroomQuizListResponse(quizzes=quizzes)
    except (
        ClassroomSessionNotFound,
        ClassroomStudentNotEnrolled,
    ) as error:
        _raise_classroom_error(error)
    except (AcademicAIConfigurationError, AcademicAIProviderError) as error:
        _raise_academic_error(error)


@router.post(
    "/sessions/{session_id}/quizzes/{quiz_id}/attempts",
    response_model=ClassroomQuizAttemptResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit classroom quiz answers and receive a scored attempt",
)
def submit_quiz(
    session_id: int,
    quiz_id: int,
    request: ClassroomQuizSubmissionRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> ClassroomQuizAttemptResponse:
    try:
        return autonomous_classroom_agent.submit_quiz(
            db,
            session_id,
            quiz_id,
            current_user.id,
            request,
        )
    except (
        ClassroomSessionNotFound,
        ClassroomStudentNotEnrolled,
        ClassroomSessionNotActive,
        ClassroomSessionCompleted,
        ClassroomQuizNotFound,
        InvalidClassroomQuizSubmission,
    ) as error:
        _raise_classroom_error(error)
    except (AcademicAIConfigurationError, AcademicAIProviderError) as error:
        _raise_academic_error(error)


@router.get(
    "/sessions/{session_id}/report",
    response_model=ClassroomSessionReport,
    summary="Generate a classroom participation and quiz report",
)
def get_session_report(
    session_id: int,
    _current_user: StaffUser,
    db: Session = Depends(get_db),
) -> ClassroomSessionReport:
    try:
        return autonomous_classroom_agent.get_report(db, session_id)
    except ClassroomSessionNotFound as error:
        _raise_classroom_error(error)


@router.post(
    "/sessions/{session_id}/complete",
    response_model=SessionCompletionResponse,
    summary="Complete a classroom session and notify all Admin accounts",
)
def complete_session(
    session_id: int,
    current_user: StaffUser,
    db: Session = Depends(get_db),
) -> SessionCompletionResponse:
    try:
        return autonomous_classroom_agent.complete_session(
            db,
            session_id,
            current_user.id,
        )
    except ClassroomSessionNotFound as error:
        _raise_classroom_error(error)
    except ClassroomCoordinatorNotConfigured as error:
        _raise_classroom_error(error)


@router.get(
    "/notifications",
    response_model=DepartmentNotificationListResponse,
    summary="List department coordinator notifications",
)
def list_notifications(
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> DepartmentNotificationListResponse:
    return autonomous_classroom_agent.list_notifications(db, current_user.id)


@router.put(
    "/notifications/{notification_id}/read",
    response_model=NotificationReadResponse,
    summary="Mark a department notification as read",
)
def mark_notification_read(
    notification_id: int,
    current_user: AdminUser,
    db: Session = Depends(get_db),
) -> NotificationReadResponse:
    try:
        return autonomous_classroom_agent.mark_notification_read(
            db,
            notification_id,
            current_user.id,
        )
    except DepartmentNotificationNotFound as error:
        _raise_classroom_error(error)
