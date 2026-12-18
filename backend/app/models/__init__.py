from app.core.database import Base
from app.models.academic import (
    AcademicQuiz,
    AcademicQuizAnswer,
    AcademicQuizAttempt,
    AcademicQuizQuestion,
    StudyMaterial,
)
from app.models.attendance import AttendanceRecord, AttendanceSession, StudentEnrollment
from app.models.classroom import (
    ClassroomActivity,
    ClassroomQuiz,
    ClassroomQuizAnswer,
    ClassroomQuizAttempt,
    ClassroomQuizQuestion,
    ClassroomSession,
    ClassroomSessionMaterial,
    DepartmentNotification,
)
from app.models.coordinator import CoordinatorTaskExecution
from app.models.multilingual import StudentLanguagePreference
from app.models.user import Admin, Faculty, Student, User, UserRole

__all__ = [
    "Admin",
    "AcademicQuiz",
    "AcademicQuizAnswer",
    "AcademicQuizAttempt",
    "AcademicQuizQuestion",
    "AttendanceRecord",
    "AttendanceSession",
    "Base",
    "ClassroomActivity",
    "ClassroomQuiz",
    "ClassroomQuizAnswer",
    "ClassroomQuizAttempt",
    "ClassroomQuizQuestion",
    "ClassroomSession",
    "ClassroomSessionMaterial",
    "CoordinatorTaskExecution",
    "DepartmentNotification",
    "Faculty",
    "Student",
    "StudentLanguagePreference",
    "StudentEnrollment",
    "StudyMaterial",
    "User",
    "UserRole",
]