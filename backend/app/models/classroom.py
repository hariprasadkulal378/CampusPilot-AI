from datetime import UTC, datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ClassroomSession(Base):
    __tablename__ = "classroom_sessions"
    __table_args__ = (
        Index("ix_classroom_sessions_schedule", "scheduled_start", "scheduled_end"),
        Index("ix_classroom_sessions_subject_class", "subject", "class_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    subject: Mapped[str] = mapped_column(String(120), nullable=False)
    class_name: Mapped[str] = mapped_column(String(120), nullable=False)
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class ClassroomSessionMaterial(Base):
    __tablename__ = "classroom_session_materials"
    __table_args__ = (
        UniqueConstraint(
            "classroom_session_id",
            "material_id",
            name="uq_classroom_session_material",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    classroom_session_id: Mapped[int] = mapped_column(
        ForeignKey("classroom_sessions.id"),
        nullable=False,
    )
    material_id: Mapped[str] = mapped_column(
        ForeignKey("study_materials.id"),
        nullable=False,
    )
    assigned_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class ClassroomQuiz(Base):
    __tablename__ = "classroom_quizzes"

    id: Mapped[int] = mapped_column(primary_key=True)
    classroom_session_id: Mapped[int] = mapped_column(
        ForeignKey("classroom_sessions.id"),
        nullable=False,
    )
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class ClassroomQuizQuestion(Base):
    __tablename__ = "classroom_quiz_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("classroom_quizzes.id"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    correct_option: Mapped[int] = mapped_column(Integer, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)


class ClassroomQuizAttempt(Base):
    __tablename__ = "classroom_quiz_attempts"
    __table_args__ = (
        Index("ix_classroom_quiz_attempts_student", "student_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    quiz_id: Mapped[int] = mapped_column(ForeignKey("classroom_quizzes.id"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    total_questions: Mapped[int] = mapped_column(Integer, nullable=False)
    percentage: Mapped[float] = mapped_column(nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class ClassroomQuizAnswer(Base):
    __tablename__ = "classroom_quiz_answers"
    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_classroom_attempt_question"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("classroom_quiz_attempts.id"),
        nullable=False,
    )
    question_id: Mapped[int] = mapped_column(
        ForeignKey("classroom_quiz_questions.id"),
        nullable=False,
    )
    selected_option: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_correct: Mapped[bool] = mapped_column(nullable=False)


class ClassroomActivity(Base):
    __tablename__ = "classroom_activities"
    __table_args__ = (
        CheckConstraint(
            "activity_type IN ('lesson_requested', 'question_asked', 'quiz_attempted', 'session_completed')",
            name="ck_classroom_activities_type",
        ),
        Index("ix_classroom_activities_session", "classroom_session_id", "created_at"),
        Index("ix_classroom_activities_actor", "actor_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    classroom_session_id: Mapped[int] = mapped_column(
        ForeignKey("classroom_sessions.id"),
        nullable=False,
    )
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    activity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict[str, int | str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )


class DepartmentNotification(Base):
    __tablename__ = "department_notifications"
    __table_args__ = (
        UniqueConstraint(
            "classroom_session_id",
            "admin_id",
            name="uq_department_notification_session_admin",
        ),
        Index("ix_department_notifications_admin", "admin_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    classroom_session_id: Mapped[int] = mapped_column(
        ForeignKey("classroom_sessions.id"),
        nullable=False,
    )
    admin_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    session_title: Mapped[str] = mapped_column(String(160), nullable=False)
    subject: Mapped[str] = mapped_column(String(120), nullable=False)
    class_name: Mapped[str] = mapped_column(String(120), nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
