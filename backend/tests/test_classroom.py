from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.agents import academic as academic_agent_module
from app.agents import multilingual as multilingual_agent_module
from app.api.schemas.academic import (
    GeneratedLessonPlan,
    GeneratedLessonSection,
    GeneratedQuizQuestion,
    GeneratedQuizResponse,
)
from app.api.schemas.multilingual import DetectedLanguage, SupportedLanguage
from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.main import app
from app.models.academic import StudyMaterial
from app.models.attendance import StudentEnrollment
from app.models.classroom import (
    ClassroomActivity,
    ClassroomQuizAnswer,
    ClassroomQuizAttempt,
    ClassroomSession,
    DepartmentNotification,
)
from app.models.user import Admin, Faculty, User, UserRole
from app.repositories.academic_vectors import RetrievedChunk
from app.services.academic_ai import AcademicAIConfigurationError


class ClassroomAIStub:
    embedding_model = "classroom-test-embedding"

    def __init__(self) -> None:
        self.last_question = ""
        self.last_contexts: list[tuple[str, int, str]] = []
        self.last_lesson_topic = ""
        self.last_quiz_context = ""

    def embed_texts(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        del task_type
        return [[float(len(text) + 1), 1.0] for text in texts]

    def answer_question(
        self,
        question: str,
        contexts: list[tuple[str, int, str]],
        simple_english: bool,
    ) -> str:
        self.last_question = question
        self.last_contexts = contexts
        return "Energy transfer is described in the assigned notes [physics.pdf, p. 1]."

    def generate_quiz(
        self,
        context: str,
        question_count: int,
        simple_english: bool,
    ) -> GeneratedQuizResponse:
        self.last_quiz_context = context
        return GeneratedQuizResponse(
            questions=[
                GeneratedQuizQuestion(
                    question=f"Question {index + 1} about the lesson?",
                    options=["First choice", "Second choice", "Third choice", "Fourth choice"],
                    correct_option=index % 4,
                    explanation=f"Explanation {index + 1} from the assigned notes.",
                )
                for index in range(question_count)
            ]
        )

    def generate_lesson_plan(
        self,
        topic: str,
        context: str,
        simple_english: bool,
    ) -> GeneratedLessonPlan:
        self.last_lesson_topic = topic
        return GeneratedLessonPlan(
            topic=topic,
            learning_objectives=["Describe energy transfer."],
            sections=[
                GeneratedLessonSection(
                    title="Core idea",
                    explanation="Energy moves between objects through interactions.",
                    key_points=["Energy can be transferred.", "The notes show an example."],
                )
            ],
            recap="Energy transfer connects the examples in the notes.",
        )

    def detect_language(self, text: str) -> DetectedLanguage:
        if any("\u0c80" <= character <= "\u0cff" for character in text):
            return DetectedLanguage.KANNADA
        if any("\u0900" <= character <= "\u097f" for character in text):
            return DetectedLanguage.HINDI
        if any(ord(character) > 127 for character in text):
            return DetectedLanguage.OTHER
        return DetectedLanguage.ENGLISH

    def translate_text(
        self,
        text: str,
        source_language: SupportedLanguage,
        target_language: SupportedLanguage,
    ) -> str:
        if source_language == target_language:
            return text
        return f"[{source_language.value}->{target_language.value}] {text}"

    def translate_texts(
        self,
        texts: list[str],
        source_language: SupportedLanguage,
        target_language: SupportedLanguage,
    ) -> list[str]:
        if source_language == target_language:
            return texts
        return [
            f"[{source_language.value}->{target_language.value}] {text}"
            for text in texts
        ]


class ClassroomVectorStoreStub:
    def __init__(self, material_id: str) -> None:
        self.material_id = material_id

    def search(
        self,
        embedding: list[float],
        limit: int,
        material_ids: list[str] | None = None,
    ) -> list[RetrievedChunk]:
        if material_ids and self.material_id not in material_ids:
            return []
        return [
            RetrievedChunk(
                material_id=self.material_id,
                filename="physics.pdf",
                page_number=1,
                chunk_index=0,
                text="Energy transfers between objects through interactions.",
                distance=0.1,
            )
        ][:limit]

    def get_material_chunks(self, material_id: str, limit: int) -> list[RetrievedChunk]:
        if material_id != self.material_id:
            return []
        return self.search([1.0, 1.0], limit, [material_id])


@pytest.fixture
def client() -> Iterator[TestClient]:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def accounts(client: TestClient) -> dict[str, dict[str, int | str]]:
    student_response = client.post(
        "/api/auth/register",
        json={
            "name": "Classroom Student",
            "email": "classroom.student@example.com",
            "password": "student-password-123",
        },
    )
    assert student_response.status_code == 201
    second_student_response = client.post(
        "/api/auth/register",
        json={
            "name": "Unenrolled Classroom Student",
            "email": "classroom.student2@example.com",
            "password": "student-password-456",
        },
    )
    assert second_student_response.status_code == 201
    records: dict[str, tuple[str, str, type[User]]] = {
        "faculty": ("Classroom Faculty", "classroom.faculty@example.com", Faculty),
        "admin": ("Classroom Admin", "classroom.admin@example.com", Admin),
        "admin_two": ("Second Admin", "classroom.admin2@example.com", Admin),
    }
    accounts_by_role: dict[str, dict[str, int | str]] = {
        "student": {
            "id": student_response.json()["id"],
            "email": "classroom.student@example.com",
            "password": "student-password-123",
        },
        "student_two": {
            "id": second_student_response.json()["id"],
            "email": "classroom.student2@example.com",
            "password": "student-password-456",
        },
    }
    for role, (name, email, model) in records.items():
        with SessionLocal() as db:
            user = model(
                name=name,
                email=email,
                password_hash=hash_password("staff-password-123"),
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            accounts_by_role[role] = {
                "id": user.id,
                "email": email,
                "password": "staff-password-123",
            }

    for account in accounts_by_role.values():
        login = client.post(
            "/api/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        assert login.status_code == 200
        account["token"] = login.json()["access_token"]
    return accounts_by_role


@pytest.fixture
def study_material(
    accounts: dict[str, dict[str, int | str]],
) -> str:
    material_id = str(uuid4())
    with SessionLocal() as db:
        db.add(
            StudyMaterial(
                id=material_id,
                filename="physics.pdf",
                uploader_id=int(accounts["faculty"]["id"]),
                page_count=1,
                chunk_count=1,
                embedding_model="classroom-test-embedding",
            )
        )
        db.commit()
    return material_id


@pytest.fixture
def classroom_ai(
    monkeypatch: pytest.MonkeyPatch,
    study_material: str,
) -> ClassroomAIStub:
    provider = ClassroomAIStub()
    vector_store = ClassroomVectorStoreStub(study_material)
    monkeypatch.setattr(academic_agent_module, "get_academic_ai_provider", lambda: provider)
    monkeypatch.setattr(multilingual_agent_module, "get_academic_ai_provider", lambda: provider)
    monkeypatch.setattr(
        academic_agent_module,
        "get_academic_vector_store",
        lambda _embedding_model: vector_store,
    )
    return provider


def _headers(accounts: dict[str, dict[str, int | str]], role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {accounts[role]['token']}"}


def _schedule_payload(start: datetime | None = None) -> dict[str, str]:
    scheduled_start = start or datetime.now(UTC) + timedelta(hours=2)
    scheduled_end = scheduled_start + timedelta(hours=1)
    return {
        "title": "Energy transfer",
        "subject": "Physics",
        "class_name": "CSE-A",
        "scheduled_start": scheduled_start.isoformat(),
        "scheduled_end": scheduled_end.isoformat(),
    }


def _create_session(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    start: datetime | None = None,
    role: str = "faculty",
) -> int:
    response = client.post(
        "/api/classroom/sessions",
        headers=_headers(accounts, role),
        json=_schedule_payload(start),
    )
    assert response.status_code == 201
    return response.json()["id"]


def _enroll_student(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    student_id: int,
) -> None:
    response = client.post(
        "/api/attendance/enrollments",
        headers=_headers(accounts, "faculty"),
        json={
            "student_id": student_id,
            "subject": "Physics",
            "class_name": "CSE-A",
        },
    )
    assert response.status_code == 201


def _assign_material(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    session_id: int,
    material_id: str,
) -> None:
    response = client.post(
        f"/api/classroom/sessions/{session_id}/materials",
        headers=_headers(accounts, "faculty"),
        json={"material_ids": [material_id]},
    )
    assert response.status_code == 200


def _activate_session(session_id: int) -> None:
    now = datetime.now(UTC)
    with SessionLocal() as db:
        session = db.get(ClassroomSession, session_id)
        assert session is not None
        session.scheduled_start = now - timedelta(minutes=10)
        session.scheduled_end = now + timedelta(minutes=20)
        db.commit()


def test_staff_schedule_sessions_and_assign_only_existing_staff_materials(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    study_material: str,
) -> None:
    student_create = client.post(
        "/api/classroom/sessions",
        headers=_headers(accounts, "student"),
        json=_schedule_payload(),
    )
    session_id = _create_session(client, accounts)
    admin_session = _create_session(client, accounts, role="admin")
    updated = client.patch(
        f"/api/classroom/sessions/{session_id}",
        headers=_headers(accounts, "faculty"),
        json={"title": "Updated energy lesson"},
    )
    student_update = client.patch(
        f"/api/classroom/sessions/{session_id}",
        headers=_headers(accounts, "student"),
        json={"title": "Unauthorized title"},
    )
    invalid_timezone = client.post(
        "/api/classroom/sessions",
        headers=_headers(accounts, "faculty"),
        json={
            **_schedule_payload(),
            "scheduled_start": "2030-01-01T10:00:00",
            "scheduled_end": "2030-01-01T11:00:00",
        },
    )
    missing_material = client.post(
        f"/api/classroom/sessions/{session_id}/materials",
        headers=_headers(accounts, "faculty"),
        json={"material_ids": ["missing-material"]},
    )
    student_assignment = client.post(
        f"/api/classroom/sessions/{session_id}/materials",
        headers=_headers(accounts, "student"),
        json={"material_ids": [study_material]},
    )
    assigned = client.post(
        f"/api/classroom/sessions/{session_id}/materials",
        headers=_headers(accounts, "faculty"),
        json={"material_ids": [study_material]},
    )
    duplicate_assignment = client.post(
        f"/api/classroom/sessions/{session_id}/materials",
        headers=_headers(accounts, "faculty"),
        json={"material_ids": [study_material, study_material]},
    )

    assert student_create.status_code == 403
    assert updated.status_code == 200
    assert updated.json()["title"] == "Updated energy lesson"
    assert student_update.status_code == 403
    assert invalid_timezone.status_code == 422
    assert missing_material.status_code == 404
    assert student_assignment.status_code == 403
    assert assigned.status_code == 200
    assert assigned.json()["material_ids"] == [study_material]
    assert duplicate_assignment.status_code == 422
    assert admin_session != session_id

    _enroll_student(client, accounts, int(accounts["student"]["id"]))
    student_sessions = client.get(
        "/api/classroom/sessions",
        headers=_headers(accounts, "student"),
    )
    assert student_sessions.status_code == 200
    assert {item["id"] for item in student_sessions.json()["sessions"]} == {
        session_id,
        admin_session,
    }
    _activate_session(session_id)
    assignment_after_start = client.post(
        f"/api/classroom/sessions/{session_id}/materials",
        headers=_headers(accounts, "faculty"),
        json={"material_ids": [study_material]},
    )
    update_after_start = client.patch(
        f"/api/classroom/sessions/{session_id}",
        headers=_headers(accounts, "faculty"),
        json={"title": "Too late"},
    )
    assert assignment_after_start.status_code == 409
    assert update_after_start.status_code == 409


def test_active_classroom_presents_grounded_lesson_and_multilingual_answers(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    study_material: str,
    classroom_ai: ClassroomAIStub,
) -> None:
    student_id = int(accounts["student"]["id"])
    _enroll_student(client, accounts, student_id)
    session_id = _create_session(client, accounts)
    _assign_material(client, accounts, session_id, study_material)
    before_session = client.post(
        f"/api/classroom/sessions/{session_id}/questions",
        headers=_headers(accounts, "student"),
        json={"question": "What is energy transfer?"},
    )
    assert before_session.status_code == 409
    _activate_session(session_id)
    preference = client.put(
        "/api/multilingual/preference",
        headers=_headers(accounts, "student"),
        json={"preferred_language": "hi"},
    )

    lesson = client.post(
        f"/api/classroom/sessions/{session_id}/lessons",
        headers=_headers(accounts, "student"),
        json={"topic": "ಶಕ್ತಿಯ ವರ್ಗಾವಣೆ", "simple_english": True},
    )
    answer = client.post(
        f"/api/classroom/sessions/{session_id}/questions",
        headers=_headers(accounts, "student"),
        json={"question": "ಶಕ್ತಿ ಹೇಗೆ ವರ್ಗಾಯಿಸುತ್ತದೆ?"},
    )
    attempts_to_select_material = client.post(
        f"/api/classroom/sessions/{session_id}/questions",
        headers=_headers(accounts, "student"),
        json={
            "question": "What is energy transfer?",
            "material_ids": ["not-assigned-material"],
        },
    )
    unenrolled_question = client.post(
        f"/api/classroom/sessions/{session_id}/questions",
        headers=_headers(accounts, "student_two"),
        json={"question": "What is energy transfer?"},
    )
    unenrolled_lesson = client.post(
        f"/api/classroom/sessions/{session_id}/lessons",
        headers=_headers(accounts, "student_two"),
        json={"topic": "Energy transfer"},
    )
    faculty_question = client.post(
        f"/api/classroom/sessions/{session_id}/questions",
        headers=_headers(accounts, "faculty"),
        json={"question": "What is energy transfer?"},
    )
    report = client.get(
        f"/api/classroom/sessions/{session_id}/report",
        headers=_headers(accounts, "faculty"),
    )

    assert preference.status_code == 200
    assert lesson.status_code == 200
    assert lesson.json()["response_language"] == "hi"
    assert lesson.json()["topic"].startswith("[en->hi]")
    assert lesson.json()["sections"][0]["title"].startswith("[en->hi]")
    assert lesson.json()["sources"][0]["material_id"] == study_material
    assert classroom_ai.last_lesson_topic.startswith("[kn->en]")
    assert answer.status_code == 200
    assert attempts_to_select_material.status_code == 422
    assert answer.json()["detected_language"] == "kn"
    assert answer.json()["response_language"] == "hi"
    assert answer.json()["answer"].startswith("[en->hi]")
    assert answer.json()["sources"][0]["material_id"] == study_material
    assert unenrolled_question.status_code == 403
    assert unenrolled_lesson.status_code == 403
    assert classroom_ai.last_question.startswith("[kn->en]")
    assert classroom_ai.last_contexts[0][0:2] == ("physics.pdf", 1)
    assert faculty_question.status_code == 403
    report_data = report.json()
    assert report_data["enrolled_students"] == 1
    assert report_data["participants"] == 1
    assert report_data["questions_asked"] == 1
    assert report_data["lessons_requested"] == 1


def test_classroom_quiz_hides_answers_scores_students_and_records_activity(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    study_material: str,
    classroom_ai: ClassroomAIStub,
) -> None:
    student_id = int(accounts["student"]["id"])
    _enroll_student(client, accounts, student_id)
    session_id = _create_session(client, accounts)
    _assign_material(client, accounts, session_id, study_material)
    quiz_response = client.post(
        f"/api/classroom/sessions/{session_id}/quizzes",
        headers=_headers(accounts, "faculty"),
        json={"question_count": 2},
    )
    _activate_session(session_id)
    student_preference = client.put(
        "/api/multilingual/preference",
        headers=_headers(accounts, "student"),
        json={"preferred_language": "kn"},
    )
    quizzes = client.get(
        f"/api/classroom/sessions/{session_id}/quizzes",
        headers=_headers(accounts, "student"),
    )
    quiz = quizzes.json()["quizzes"][0]
    unenrolled_quizzes = client.get(
        f"/api/classroom/sessions/{session_id}/quizzes",
        headers=_headers(accounts, "student_two"),
    )
    student_attempt = client.post(
        f"/api/classroom/sessions/{session_id}/quizzes/{quiz['id']}/attempts",
        headers=_headers(accounts, "student"),
        json={
            "answers": [
                {"question_id": quiz["questions"][0]["id"], "selected_option": 0},
                {"question_id": quiz["questions"][1]["id"], "selected_option": 0},
            ]
        },
    )
    invalid_attempt = client.post(
        f"/api/classroom/sessions/{session_id}/quizzes/{quiz['id']}/attempts",
        headers=_headers(accounts, "student"),
        json={"answers": [{"question_id": 999999, "selected_option": 0}]},
    )
    faculty_attempt = client.post(
        f"/api/classroom/sessions/{session_id}/quizzes/{quiz['id']}/attempts",
        headers=_headers(accounts, "faculty"),
        json={"answers": []},
    )
    report = client.get(
        f"/api/classroom/sessions/{session_id}/report",
        headers=_headers(accounts, "faculty"),
    )

    assert quiz_response.status_code == 201
    assert "Energy transfers between objects" in classroom_ai.last_quiz_context
    assert student_preference.status_code == 200
    assert quizzes.status_code == 200
    assert unenrolled_quizzes.status_code == 403
    assert len(quiz["questions"]) == 2
    assert all("correct_option" not in question for question in quiz["questions"])
    assert quiz["questions"][0]["question"].startswith("[en->kn]")
    assert student_attempt.status_code == 201
    result = student_attempt.json()
    assert result["score"] == 1
    assert result["total_questions"] == 2
    assert result["percentage"] == 50
    assert result["answers"][0]["is_correct"] is True
    assert result["answers"][0]["explanation"].startswith("[en->kn]")
    assert invalid_attempt.status_code == 422
    assert faculty_attempt.status_code == 403
    report_data = report.json()
    assert report_data["quiz_attempts"] == 1
    assert report_data["average_quiz_percentage"] == 50
    assert report_data["students"][0]["quiz_attempts"] == 1
    assert classroom_ai.embedding_model == "classroom-test-embedding"
    with SessionLocal() as db:
        attempt = db.get(ClassroomQuizAttempt, result["attempt_id"])
        assert attempt is not None
        assert attempt.score == 1
        assert db.scalar(
            select(ClassroomQuizAnswer.id).where(
                ClassroomQuizAnswer.attempt_id == attempt.id
            )
        ) is not None
        assert db.scalar(
            select(ClassroomActivity.id).where(
                ClassroomActivity.classroom_session_id == session_id,
                ClassroomActivity.actor_id == student_id,
                ClassroomActivity.activity_type == "quiz_attempted",
            )
        ) is not None


def test_completing_session_notifies_all_admins_once_and_restricts_reports(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    session_id = _create_session(client, accounts)
    unauthorized_complete = client.post(
        f"/api/classroom/sessions/{session_id}/complete",
        headers=_headers(accounts, "student"),
    )
    completed = client.post(
        f"/api/classroom/sessions/{session_id}/complete",
        headers=_headers(accounts, "faculty"),
    )
    repeated = client.post(
        f"/api/classroom/sessions/{session_id}/complete",
        headers=_headers(accounts, "faculty"),
    )
    admin_notifications = client.get(
        "/api/classroom/notifications",
        headers=_headers(accounts, "admin"),
    )
    second_admin_notifications = client.get(
        "/api/classroom/notifications",
        headers=_headers(accounts, "admin_two"),
    )
    student_notifications = client.get(
        "/api/classroom/notifications",
        headers=_headers(accounts, "student"),
    )
    notification_id = admin_notifications.json()["notifications"][0]["id"]
    read = client.put(
        f"/api/classroom/notifications/{notification_id}/read",
        headers=_headers(accounts, "admin"),
    )
    cross_admin_read = client.put(
        f"/api/classroom/notifications/{notification_id}/read",
        headers=_headers(accounts, "admin_two"),
    )
    student_report = client.get(
        f"/api/classroom/sessions/{session_id}/report",
        headers=_headers(accounts, "student"),
    )
    faculty_report = client.get(
        f"/api/classroom/sessions/{session_id}/report",
        headers=_headers(accounts, "faculty"),
    )

    assert unauthorized_complete.status_code == 403
    assert completed.status_code == 200
    assert completed.json()["session"]["status"] == "completed"
    assert completed.json()["notifications_created"] == 2
    assert repeated.status_code == 200
    assert repeated.json()["notifications_created"] == 0
    assert len(admin_notifications.json()["notifications"]) == 1
    assert len(second_admin_notifications.json()["notifications"]) == 1
    assert student_notifications.status_code == 403
    assert read.status_code == 200
    assert cross_admin_read.status_code == 404
    assert student_report.status_code == 403
    assert faculty_report.status_code == 200
    with SessionLocal() as db:
        assert db.query(DepartmentNotification).filter_by(
            classroom_session_id=session_id
        ).count() == 2


def test_session_report_includes_enrolled_students_without_participation(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    _enroll_student(client, accounts, int(accounts["student"]["id"]))
    _enroll_student(client, accounts, int(accounts["student_two"]["id"]))
    session_id = _create_session(client, accounts)

    report = client.get(
        f"/api/classroom/sessions/{session_id}/report",
        headers=_headers(accounts, "faculty"),
    )

    assert report.status_code == 200
    result = report.json()
    assert result["enrolled_students"] == 2
    assert result["participants"] == 0
    assert result["total_activities"] == 0
    assert result["quiz_attempts"] == 0
    assert {item["activity_count"] for item in result["students"]} == {0}
    assert all(item["average_quiz_percentage"] is None for item in result["students"])


def test_completion_requires_an_active_admin_recipient(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    session_id = _create_session(client, accounts)
    with SessionLocal() as db:
        db.execute(delete(User).where(User.role == UserRole.ADMIN))
        db.commit()

    response = client.post(
        f"/api/classroom/sessions/{session_id}/complete",
        headers=_headers(accounts, "faculty"),
    )

    assert response.status_code == 503
    with SessionLocal() as db:
        classroom_session = db.get(ClassroomSession, session_id)
        assert classroom_session is not None
        assert classroom_session.completed_at is None
        assert db.query(DepartmentNotification).filter_by(
            classroom_session_id=session_id
        ).count() == 0


def test_classroom_ai_configuration_errors_are_reported_without_activity(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    study_material: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student_id = int(accounts["student"]["id"])
    _enroll_student(client, accounts, student_id)
    session_id = _create_session(client, accounts)
    _assign_material(client, accounts, session_id, study_material)
    _activate_session(session_id)

    def unavailable_provider() -> None:
        raise AcademicAIConfigurationError(
            "Academic AI is not configured. Set OPENAI_API_KEY in backend/.env."
        )

    monkeypatch.setattr(academic_agent_module, "get_academic_ai_provider", unavailable_provider)
    monkeypatch.setattr(multilingual_agent_module, "get_academic_ai_provider", unavailable_provider)
    response = client.post(
        f"/api/classroom/sessions/{session_id}/questions",
        headers=_headers(accounts, "student"),
        json={"question": "What does the material explain?"},
    )

    assert response.status_code == 503
    with SessionLocal() as db:
        assert db.query(ClassroomActivity).filter_by(
            classroom_session_id=session_id,
            actor_id=student_id,
        ).count() == 0
