from datetime import datetime
from typing import Annotated, Any, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field

from app.api.schemas.academic import AcademicQuestionRequest
from app.api.schemas.attendance import AttendanceRequest
from app.api.schemas.classroom import (
    ClassroomLessonRequest,
    ClassroomQuizCreateRequest,
    ClassroomQuizSubmissionRequest,
)


class AcademicQuestionTask(AcademicQuestionRequest):
    task: Literal["academic_question"]


class ClassroomLessonTask(ClassroomLessonRequest):
    task: Literal["classroom_lesson"]
    session_id: int = Field(gt=0)


class ClassroomQuizGenerateTask(ClassroomQuizCreateRequest):
    task: Literal["classroom_quiz_generate"]
    session_id: int = Field(gt=0)


class ClassroomQuizEvaluateTask(ClassroomQuizSubmissionRequest):
    task: Literal["classroom_quiz_evaluate"]
    session_id: int = Field(gt=0)
    quiz_id: int = Field(gt=0)


class AttendanceReportTask(AttendanceRequest):
    task: Literal["attendance_report"]


class ClassroomCompleteAndReportTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: Literal["classroom_complete_and_report"]
    session_id: int = Field(gt=0)


CoordinatorTaskRequest: TypeAlias = Annotated[
    AcademicQuestionTask
    | ClassroomLessonTask
    | ClassroomQuizGenerateTask
    | ClassroomQuizEvaluateTask
    | AttendanceReportTask
    | ClassroomCompleteAndReportTask,
    Field(discriminator="task"),
]


class CoordinatorExecutionResponse(BaseModel):
    execution_id: str
    task: str
    status: Literal["completed"]
    selected_agents: list[str]
    started_at: datetime
    completed_at: datetime
    result: dict[str, Any]


class CoordinatorExecutionLog(BaseModel):
    execution_id: str
    task: str
    status: Literal["running", "completed", "failed"]
    selected_agents: list[str]
    started_at: datetime
    completed_at: datetime | None
    error_code: str | None


class CoordinatorExecutionLogList(BaseModel):
    executions: list[CoordinatorExecutionLog]
