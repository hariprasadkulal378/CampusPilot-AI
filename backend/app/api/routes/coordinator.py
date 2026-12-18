from http import HTTPStatus
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.agents.academic import (
    EmbeddingModelMismatch,
    NoRelevantStudyMaterial,
    StudyMaterialNotFound,
)
from app.agents.classroom import (
    ClassroomCoordinatorNotConfigured,
    ClassroomMaterialsNotAssigned,
    ClassroomQuizNotFound,
    ClassroomSessionCompleted,
    ClassroomSessionNotActive,
    ClassroomSessionNotFound,
    ClassroomStudentNotEnrolled,
    InvalidClassroomQuizSubmission,
)
from app.agents.coordinator import (
    CoordinatorExecutionFailure,
    CoordinatorPermissionDenied,
    central_coordinator_agent,
)
from app.agents.multilingual import UnsupportedLanguage
from app.api.dependencies import get_current_user
from app.api.schemas.coordinator import (
    CoordinatorExecutionLogList,
    CoordinatorExecutionResponse,
    CoordinatorTaskRequest,
)
from app.core.database import get_db
from app.models.user import User
from app.repositories.academic_vectors import AcademicVectorStoreError
from app.services.academic_ai import (
    AcademicAIConfigurationError,
    AcademicAIProviderError,
    AcademicAIRateLimitError,
)

router = APIRouter(prefix="/api/coordinator", tags=["central coordinator"])
AuthenticatedUser = Annotated[User, Depends(get_current_user)]


def _raise_agent_failure(failure: CoordinatorExecutionFailure) -> NoReturn:
    error = failure.cause
    execution_info = {"execution_id": failure.execution_id}

    if isinstance(error, UnsupportedLanguage):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail={**execution_info, "message": "The requested language is unsupported"},
        ) from error
    if isinstance(error, ClassroomStudentNotEnrolled):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={**execution_info, "message": "Student is not enrolled in this session"},
        ) from error
    if isinstance(error, (ClassroomSessionNotFound, ClassroomQuizNotFound, StudyMaterialNotFound)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={**execution_info, "message": "A requested resource was not found"},
        ) from error
    if isinstance(error, NoRelevantStudyMaterial):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={**execution_info, "message": "No relevant assigned study material was found"},
        ) from error
    if isinstance(error, EmbeddingModelMismatch):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={**execution_info, "message": "Study material uses a different embedding model"},
        ) from error
    if isinstance(error, (ClassroomSessionNotActive, ClassroomSessionCompleted)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={**execution_info, "message": "Classroom session is not available for this operation"},
        ) from error
    if isinstance(error, ClassroomMaterialsNotAssigned):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={**execution_info, "message": "No approved materials are assigned to this session"},
        ) from error
    if isinstance(error, InvalidClassroomQuizSubmission):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail={**execution_info, "message": "Submission contains question IDs outside this quiz"},
        ) from error
    if isinstance(error, ClassroomCoordinatorNotConfigured):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={**execution_info, "message": "No active Admin is configured for notifications"},
        ) from error
    if isinstance(error, (AcademicAIConfigurationError, AcademicVectorStoreError)):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={**execution_info, "message": "An AI or academic storage service is unavailable"},
        ) from error
    if isinstance(error, AcademicAIRateLimitError):
        raise HTTPException(
            status_code=HTTPStatus.TOO_MANY_REQUESTS,
            detail={**execution_info, "message": str(error)},
        ) from error
    if isinstance(error, AcademicAIProviderError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={**execution_info, "message": "The configured AI provider failed"},
        ) from error

    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={**execution_info, "message": "The coordinator task failed unexpectedly"},
    ) from error


@router.post(
    "/execute",
    response_model=CoordinatorExecutionResponse,
    summary="Route a campus task to the appropriate agent workflow",
)
def execute_task(
    request: CoordinatorTaskRequest,
    current_user: AuthenticatedUser,
    db: Session = Depends(get_db),
) -> CoordinatorExecutionResponse:
    try:
        return central_coordinator_agent.execute(db, current_user, request)
    except CoordinatorPermissionDenied:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role is not permitted to execute this task",
        ) from None
    except CoordinatorExecutionFailure as failure:
        _raise_agent_failure(failure)


@router.get(
    "/executions",
    response_model=CoordinatorExecutionLogList,
    summary="List the authenticated user's coordinator execution history",
)
def list_executions(
    current_user: AuthenticatedUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    db: Session = Depends(get_db),
) -> CoordinatorExecutionLogList:
    return central_coordinator_agent.list_executions(
        db,
        current_user.id,
        limit,
        offset,
    )
