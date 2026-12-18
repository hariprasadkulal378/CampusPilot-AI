from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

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
from app.models.attendance import AttendanceRecord, AttendanceSession, StudentEnrollment
from app.models.classroom import ClassroomSession
from app.models.coordinator import CoordinatorTaskExecution
from app.models.user import Admin, Faculty
from app.repositories.academic_vectors import RetrievedChunk


class CoordinatorAIStub:
    embedding_model = "coordinator-test-embedding"

    def __init__(self) -> None:
        self.last_question = ""
        self.last_lesson_topic = ""
        self.last_quiz_count = 0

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
        _simple_english: bool,
    ) -> str:
        self.last_question = question
        assert contexts
        return "Energy transfer is explained in the assigned material."

    def generate_lesson_plan(
        self,
        topic: str,
        context: str,
        _simple_english: bool,
    ) -> GeneratedLessonPlan:
        self.last_lesson_topic = topic
        assert context
        return GeneratedLessonPlan(
            topic=topic,
            learning_objectives=["Explain energy transfer."],
            sections=[
                GeneratedLessonSection(
                    title="Energy transfer",
                    explanation="Energy moves between objects.",
                    key_points=["Interactions transfer energy."],
                )
            ],
            recap="Energy transfer occurs through interactions.",
        )

    def generate_quiz(
        self,
        context: str,
        question_count: int,
        _simple_english: bool,
    ) -> GeneratedQuizResponse:
        assert context
        self.last_quiz_count = question_count
        return GeneratedQuizResponse(
            questions=[
                GeneratedQuizQuestion(
                    question=f"Question {index + 1} about energy transfer?",
                    options=["Transfer", "Creation", "Deletion", "None"],
                    correct_option=0,
                    explanation="The assigned material describes energy transfer.",
                )
                for index in range(question_count)
            ]
        )

    def detect_language(self, text: str) -> DetectedLanguage:
        if any("\u0c80" <= char <= "\u0cff" for char in text):
            return DetectedLanguage.KANNADA
        if any("\u0900" <= char <= "\u097f" for char in text):
            return DetectedLanguage.HINDI
        if any(ord(char) > 127 for char in text):
            return DetectedLanguage.OTHER
        return DetectedLanguage.ENGLISH

    def translate_text(
        self,
        text: str,
        source_language: SupportedLanguage,
        target_language: SupportedLanguage,
    ) -> str:
        return text if source_language == target_language else f"[{target_language.value}] {text}"

    def translate_texts(
        self,
        texts: list[str],
        source_language: SupportedLanguage,
        target_language: SupportedLanguage,
    ) -> list[str]:
        if source_language == target_language:
            return texts
        return [f"[{target_language.value}] {text}" for text in texts]


class CoordinatorVectorStoreStub:
    def __init__(self, material_id: str) -> None:
        self.material_id = material_id

    def search(
        self,
        _embedding: list[float],
        limit: int,
        material_ids: list[str] | None = None,
    ) -> list[RetrievedChunk]:
        if material_ids and self.material_id not in material_ids:
            return []
        return [
            RetrievedChunk(
                material_id=self.material_id,
                filename="energy.pdf",
                page_number=1,
                chunk_index=0,
                text="Energy transfers between objects through interactions.",
                distance=0.1,
            )
        ][:limit]

    def get_material_chunks(self, material_id: str, limit: int) -> list[RetrievedChunk]:
        return self.search([1.0, 1.0], limit, [material_id])


@pytest.fixture
def coordinator_client() -> Iterator[TestClient]:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def coordinator_accounts(
    coordinator_client: TestClient,
) -> dict[str, dict[str, int | str]]:
    student_response = coordinator_client.post(
        "/api/auth/register",
        json={
            "name": "Coordinator Student",
            "email": "coordinator.student@example.com",
            "password": "student-password-123",
        },
    )
    assert student_response.status_code == 201
    accounts: dict[str, dict[str, int | str]] = {
        "student": {
            "id": student_response.json()["id"],
            "email": "coordinator.student@example.com",
            "password": "student-password-123",
        }
    }
    for role, model, email in (
        ("faculty", Faculty, "coordinator.faculty@example.com"),
        ("admin", Admin, "coordinator.admin@example.com"),
    ):
        with SessionLocal() as db:
            user = model(
                name=f"Coordinator {role.title()}",
                email=email,
                password_hash=hash_password("staff-password-123"),
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            accounts[role] = {
                "id": user.id,
                "email": email,
                "password": "staff-password-123",
            }

    for account in accounts.values():
        response = coordinator_client.post(
            "/api/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        assert response.status_code == 200
        account["token"] = response.json()["access_token"]
    return accounts


@pytest.fixture
def coordinator_material(
    coordinator_accounts: dict[str, dict[str, int | str]],
) -> str:
    material_id = str(uuid4())
    with SessionLocal() as db:
        db.add(
            StudyMaterial(
                id=material_id,
                filename="energy.pdf",
                uploader_id=int(coordinator_accounts["faculty"]["id"]),
                page_count=1,
                chunk_count=1,
                embedding_model=CoordinatorAIStub.embedding_model,
            )
        )
        db.commit()
    return material_id


@pytest.fixture
def coordinator_ai(
    monkeypatch: pytest.MonkeyPatch,
    coordinator_material: str,
) -> CoordinatorAIStub:
    provider = CoordinatorAIStub()
    vector_store = CoordinatorVectorStoreStub(coordinator_material)
    monkeypatch.setattr(academic_agent_module, "get_academic_ai_provider", lambda: provider)
    monkeypatch.setattr(
        multilingual_agent_module,
        "get_academic_ai_provider",
        lambda: provider,
    )
    monkeypatch.setattr(
        academic_agent_module,
        "get_academic_vector_store",
        lambda _model: vector_store,
    )
    return provider


def _headers(
    accounts: dict[str, dict[str, int | str]],
    role: str,
) -> dict[str, str]:
    return {"Authorization": f"Bearer {accounts[role]['token']}"}


def _enroll_student(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    response = client.post(
        "/api/attendance/enrollments",
        headers=_headers(accounts, "faculty"),
        json={
            "student_id": accounts["student"]["id"],
            "subject": "Physics",
            "class_name": "CSE-A",
        },
    )
    assert response.status_code == 201


def _create_classroom_session(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    material_id: str,
) -> int:
    start = datetime.now(UTC) + timedelta(hours=2)
    response = client.post(
        "/api/classroom/sessions",
        headers=_headers(accounts, "faculty"),
        json={
            "title": "Energy transfer",
            "subject": "Physics",
            "class_name": "CSE-A",
            "scheduled_start": start.isoformat(),
            "scheduled_end": (start + timedelta(hours=1)).isoformat(),
        },
    )
    assert response.status_code == 201
    session_id = response.json()["id"]
    assignment = client.post(
        f"/api/classroom/sessions/{session_id}/materials",
        headers=_headers(accounts, "faculty"),
        json={"material_ids": [material_id]},
    )
    assert assignment.status_code == 200
    with SessionLocal() as db:
        session = db.get(ClassroomSession, session_id)
        assert session is not None
        session.scheduled_start = datetime.now(UTC) - timedelta(minutes=5)
        session.scheduled_end = datetime.now(UTC) + timedelta(minutes=30)
        db.commit()
    return session_id


def test_coordinator_routes_multilingual_question_and_classroom_lesson(
    coordinator_client: TestClient,
    coordinator_accounts: dict[str, dict[str, int | str]],
    coordinator_material: str,
    coordinator_ai: CoordinatorAIStub,
) -> None:
    _enroll_student(coordinator_client, coordinator_accounts)
    session_id = _create_classroom_session(
        coordinator_client,
        coordinator_accounts,
        coordinator_material,
    )

    question_response = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "student"),
        json={
            "task": "academic_question",
            "question": "How does energy transfer?",
            "material_ids": [coordinator_material],
        },
    )
    lesson_response = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "student"),
        json={
            "task": "classroom_lesson",
            "session_id": session_id,
            "topic": "Energy transfer",
        },
    )

    assert question_response.status_code == 200
    question_result = question_response.json()
    assert question_result["result"]["answer"].startswith("Energy transfer")
    assert question_result["selected_agents"] == ["multilingual", "academic"]
    assert question_result["result"]["sources"][0]["material_id"] == coordinator_material
    assert coordinator_ai.last_question == "How does energy transfer?"
    assert lesson_response.status_code == 200
    lesson_result = lesson_response.json()
    assert lesson_result["result"]["topic"] == "Energy transfer"
    assert lesson_result["selected_agents"] == ["classroom", "multilingual", "academic"]


def test_coordinator_routes_quiz_generation_and_evaluation(
    coordinator_client: TestClient,
    coordinator_accounts: dict[str, dict[str, int | str]],
    coordinator_material: str,
    coordinator_ai: CoordinatorAIStub,
) -> None:
    _enroll_student(coordinator_client, coordinator_accounts)
    session_id = _create_classroom_session(
        coordinator_client,
        coordinator_accounts,
        coordinator_material,
    )
    generated = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "faculty"),
        json={
            "task": "classroom_quiz_generate",
            "session_id": session_id,
            "question_count": 2,
        },
    )
    assert generated.status_code == 200
    quiz_result = generated.json()["result"]
    assert len(quiz_result["questions"]) == 2
    assert generated.json()["selected_agents"] == ["classroom", "academic"]
    assert coordinator_ai.last_quiz_count == 2

    evaluated = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "student"),
        json={
            "task": "classroom_quiz_evaluate",
            "session_id": session_id,
            "quiz_id": quiz_result["id"],
            "answers": [
                {"question_id": item["id"], "selected_option": 0}
                for item in quiz_result["questions"]
            ],
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["result"]["percentage"] == 100
    assert evaluated.json()["selected_agents"] == ["classroom", "multilingual"]


def test_coordinator_routes_attendance_report_and_persists_execution_log(
    coordinator_client: TestClient,
    coordinator_accounts: dict[str, dict[str, int | str]],
) -> None:
    _enroll_student(coordinator_client, coordinator_accounts)
    now = datetime.now(UTC)
    with SessionLocal() as db:
        student_enrollment = db.query(StudentEnrollment).first()
        assert student_enrollment is not None
        student_enrollment.created_at = now - timedelta(minutes=20)
        attendance_session = AttendanceSession(
            subject="Physics",
            class_name="CSE-A",
            created_by_id=int(coordinator_accounts["faculty"]["id"]),
            qr_token_hash="a" * 64,
            created_at=now - timedelta(minutes=10),
            expires_at=now - timedelta(minutes=5),
        )
        db.add(attendance_session)
        db.flush()
        db.add(
            AttendanceRecord(
                session_id=attendance_session.id,
                student_id=int(coordinator_accounts["student"]["id"]),
                marked_at=now - timedelta(minutes=8),
            )
        )
        db.commit()

    response = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "faculty"),
        json={
            "task": "attendance_report",
            "subject": "Physics",
            "class_name": "CSE-A",
        },
    )

    assert response.status_code == 200
    result = response.json()
    assert result["selected_agents"] == ["attendance"]
    assert result["result"]["sessions_held"] == 1
    assert result["result"]["students"][0]["attendance_percentage"] == 100
    logs = coordinator_client.get(
        "/api/coordinator/executions",
        headers=_headers(coordinator_accounts, "faculty"),
    )
    assert logs.status_code == 200
    assert logs.json()["executions"][0]["execution_id"] == result["execution_id"]
    assert logs.json()["executions"][0]["status"] == "completed"


def test_coordinator_completes_session_and_returns_report(
    coordinator_client: TestClient,
    coordinator_accounts: dict[str, dict[str, int | str]],
    coordinator_material: str,
) -> None:
    _enroll_student(coordinator_client, coordinator_accounts)
    session_id = _create_classroom_session(
        coordinator_client,
        coordinator_accounts,
        coordinator_material,
    )

    response = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "faculty"),
        json={
            "task": "classroom_complete_and_report",
            "session_id": session_id,
        },
    )

    assert response.status_code == 200
    result = response.json()["result"]
    assert result["completion"]["session"]["status"] == "completed"
    assert result["completion"]["notifications_created"] == 1
    assert result["report"]["session"]["status"] == "completed"
    assert result["report"]["enrolled_students"] == 1


def test_coordinator_enforces_roles_and_logs_agent_errors(
    coordinator_client: TestClient,
    coordinator_accounts: dict[str, dict[str, int | str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    forbidden = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "student"),
        json={
            "task": "attendance_report",
            "subject": "Physics",
            "class_name": "CSE-A",
        },
    )
    assert forbidden.status_code == 403
    with SessionLocal() as db:
        assert db.query(CoordinatorTaskExecution).count() == 0

    provider = CoordinatorAIStub()
    monkeypatch.setattr(
        multilingual_agent_module,
        "get_academic_ai_provider",
        lambda: provider,
    )
    unsupported = coordinator_client.post(
        "/api/coordinator/execute",
        headers=_headers(coordinator_accounts, "student"),
        json={
            "task": "academic_question",
            "question": "¿Qué es energía?",
        },
    )
    assert unsupported.status_code == 422
    execution_id = unsupported.json()["detail"]["execution_id"]
    with SessionLocal() as db:
        execution = db.get(CoordinatorTaskExecution, execution_id)
        assert execution is not None
        assert execution.status == "failed"
        assert execution.error_code == "unsupported_language"
