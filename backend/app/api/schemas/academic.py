from datetime import datetime

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class StudyMaterialResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    uploader_id: int
    page_count: int
    chunk_count: int
    created_at: datetime


class AcademicQuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=3, max_length=2000)
    material_ids: list[str] | None = Field(default=None, min_length=1, max_length=20)
    simple_english: bool = False

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, question: str) -> str:
        normalized_question = question.strip()
        if not normalized_question:
            raise ValueError("Question must contain at least one non-whitespace character")
        return normalized_question


class SourceReference(BaseModel):
    material_id: str
    filename: str
    page_number: int
    chunk_index: int


class AcademicAnswerResponse(BaseModel):
    answer: str
    sources: list[SourceReference]


class GeneratedQuizQuestion(BaseModel):
    question: str = Field(min_length=5, max_length=1000)
    options: list[str] = Field(min_length=4, max_length=4)
    correct_option: int = Field(ge=0, le=3)
    explanation: str = Field(min_length=1, max_length=2000)

    @field_validator("options")
    @classmethod
    def options_must_be_distinct(cls, options: list[str]) -> list[str]:
        normalized_options = [option.strip().casefold() for option in options]
        if any(not option for option in normalized_options) or len(set(normalized_options)) != 4:
            raise ValueError("Each multiple-choice option must be non-empty and distinct")
        return [option.strip() for option in options]


class GeneratedQuizResponse(BaseModel):
    questions: list[GeneratedQuizQuestion] = Field(min_length=1, max_length=10)


class GeneratedLessonSection(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    explanation: str = Field(min_length=1, max_length=3000)
    key_points: list[str] = Field(min_length=1, max_length=8)


class GeneratedLessonPlan(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    learning_objectives: list[str] = Field(min_length=1, max_length=8)
    sections: list[GeneratedLessonSection] = Field(min_length=1, max_length=8)
    recap: str = Field(min_length=1, max_length=2000)


class QuizGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_id: str = Field(min_length=1, max_length=36)
    question_count: int = Field(default=5, ge=1, le=10)
    simple_english: bool = False


class QuizQuestionResponse(BaseModel):
    id: int
    position: int
    question: str
    options: list[str]


class QuizResponse(BaseModel):
    id: int
    material_id: str
    material_filename: str
    created_at: datetime
    questions: list[QuizQuestionResponse]


class QuizAnswerSubmission(BaseModel):
    question_id: int = Field(gt=0)
    selected_option: int | None = Field(default=None, ge=0, le=3)


class QuizSubmissionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: list[QuizAnswerSubmission] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def question_ids_must_be_unique(self) -> "QuizSubmissionRequest":
        question_ids = [answer.question_id for answer in self.answers]
        if len(question_ids) != len(set(question_ids)):
            raise ValueError("Each quiz question may be answered only once")
        return self


class QuizAnswerResult(BaseModel):
    question_id: int
    selected_option: int | None
    correct_option: int
    is_correct: bool
    explanation: str


class QuizAttemptResponse(BaseModel):
    attempt_id: int
    score: int
    total_questions: int
    percentage: float
    submitted_at: datetime
    answers: list[QuizAnswerResult]
