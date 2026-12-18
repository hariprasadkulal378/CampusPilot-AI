from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.api.schemas.academic import SourceReference


class ClassroomSessionStatus(str, Enum):
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    AWAITING_COMPLETION = "awaiting_completion"
    COMPLETED = "completed"


class ClassroomSessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=160)
    subject: str = Field(min_length=1, max_length=120)
    class_name: str = Field(min_length=1, max_length=120)
    scheduled_start: datetime
    scheduled_end: datetime

    @field_validator("title", "subject", "class_name")
    @classmethod
    def values_must_not_be_blank(cls, value: str) -> str:
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("Value must contain at least one non-whitespace character")
        return normalized_value

    @field_validator("scheduled_start", "scheduled_end")
    @classmethod
    def schedule_must_include_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Scheduled times must include a timezone offset")
        return value

    @model_validator(mode="after")
    def schedule_end_must_follow_start(self) -> "ClassroomSessionCreateRequest":
        if self.scheduled_end <= self.scheduled_start:
            raise ValueError("Scheduled end must be later than scheduled start")
        return self


class ClassroomSessionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=160)
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None

    @field_validator("title")
    @classmethod
    def title_must_not_be_blank(cls, title: str | None) -> str | None:
        if title is None:
            return None
        normalized_title = title.strip()
        if not normalized_title:
            raise ValueError("Title must contain at least one non-whitespace character")
        return normalized_title

    @field_validator("scheduled_start", "scheduled_end")
    @classmethod
    def schedule_must_include_timezone(
        cls,
        value: datetime | None,
    ) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Scheduled times must include a timezone offset")
        return value

    @model_validator(mode="after")
    def at_least_one_field_must_be_set(self) -> "ClassroomSessionUpdateRequest":
        if self.title is None and self.scheduled_start is None and self.scheduled_end is None:
            raise ValueError("Provide a title or at least one scheduled time to update")
        if (
            self.scheduled_start is not None
            and self.scheduled_end is not None
            and self.scheduled_end <= self.scheduled_start
        ):
            raise ValueError("Scheduled end must be later than scheduled start")
        return self


class ClassroomSessionResponse(BaseModel):
    id: int
    title: str
    subject: str
    class_name: str
    scheduled_start: datetime
    scheduled_end: datetime
    status: ClassroomSessionStatus
    created_by_id: int
    created_at: datetime
    completed_at: datetime | None
    assigned_material_ids: list[str]


class ClassroomSessionListResponse(BaseModel):
    sessions: list[ClassroomSessionResponse]


class ClassroomMaterialAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_ids: list[str] = Field(min_length=1, max_length=20)

    @field_validator("material_ids")
    @classmethod
    def material_ids_must_be_unique(cls, material_ids: list[str]) -> list[str]:
        if len(material_ids) != len(set(material_ids)):
            raise ValueError("Each study material may be assigned only once")
        return material_ids


class ClassroomMaterialAssignmentResponse(BaseModel):
    session_id: int
    material_ids: list[str]


class ClassroomLessonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=2, max_length=200)
    simple_english: bool = False

    @field_validator("topic")
    @classmethod
    def topic_must_not_be_blank(cls, topic: str) -> str:
        normalized_topic = topic.strip()
        if not normalized_topic:
            raise ValueError("Topic must contain at least one non-whitespace character")
        return normalized_topic


class ClassroomLessonSection(BaseModel):
    title: str
    explanation: str
    key_points: list[str]


class ClassroomLessonResponse(BaseModel):
    session_id: int
    topic: str
    learning_objectives: list[str]
    sections: list[ClassroomLessonSection]
    recap: str
    response_language: str
    sources: list[SourceReference]


class ClassroomQuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=2000)
    simple_english: bool = False

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, question: str) -> str:
        normalized_question = question.strip()
        if not normalized_question:
            raise ValueError("Question must contain at least one non-whitespace character")
        return normalized_question


class ClassroomQuizCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_count: int = Field(default=5, ge=1, le=10)
    simple_english: bool = False


class ClassroomQuizQuestionResponse(BaseModel):
    id: int
    position: int
    question: str
    options: list[str]


class ClassroomQuizResponse(BaseModel):
    id: int
    session_id: int
    title: str
    created_at: datetime
    questions: list[ClassroomQuizQuestionResponse]


class ClassroomQuizListResponse(BaseModel):
    quizzes: list[ClassroomQuizResponse]


class ClassroomQuizAnswerSubmission(BaseModel):
    question_id: int = Field(gt=0)
    selected_option: int | None = Field(default=None, ge=0, le=3)


class ClassroomQuizSubmissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[ClassroomQuizAnswerSubmission] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def question_ids_must_be_unique(self) -> "ClassroomQuizSubmissionRequest":
        question_ids = [answer.question_id for answer in self.answers]
        if len(question_ids) != len(set(question_ids)):
            raise ValueError("Each quiz question may be answered only once")
        return self


class ClassroomQuizAnswerResult(BaseModel):
    question_id: int
    selected_option: int | None
    correct_option: int
    is_correct: bool
    explanation: str


class ClassroomQuizAttemptResponse(BaseModel):
    attempt_id: int
    quiz_id: int
    score: int
    total_questions: int
    percentage: float
    submitted_at: datetime
    answers: list[ClassroomQuizAnswerResult]


class ClassroomParticipantReport(BaseModel):
    student_id: int
    student_name: str
    activity_count: int
    questions_asked: int
    lessons_requested: int
    quiz_attempts: int
    average_quiz_percentage: float | None


class ClassroomSessionReport(BaseModel):
    session: ClassroomSessionResponse
    enrolled_students: int
    participants: int
    total_activities: int
    questions_asked: int
    lessons_requested: int
    quiz_attempts: int
    average_quiz_percentage: float | None
    students: list[ClassroomParticipantReport]


class DepartmentNotificationResponse(BaseModel):
    id: int
    session_id: int
    session_title: str
    subject: str
    class_name: str
    completed_at: datetime
    created_at: datetime
    read_at: datetime | None


class DepartmentNotificationListResponse(BaseModel):
    notifications: list[DepartmentNotificationResponse]


class SessionCompletionResponse(BaseModel):
    session: ClassroomSessionResponse
    notifications_created: int


class NotificationReadResponse(BaseModel):
    id: int
    read_at: datetime
