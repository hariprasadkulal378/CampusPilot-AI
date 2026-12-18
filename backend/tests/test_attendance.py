import base64
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.agents.attendance import attendance_agent
from app.api.schemas.attendance import AttendanceSessionCreateRequest
from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.main import app
from app.models.attendance import AttendanceSession, StudentEnrollment
from app.models.user import Admin, Faculty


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
            "name": "Student One",
            "email": "student.one@example.com",
            "password": "student-password-123",
        },
    )
    assert student_response.status_code == 201
    student = student_response.json()

    account_data = {
        "faculty": ("Faculty One", "faculty.one@example.com", "faculty-password-123", Faculty),
        "admin": ("Admin One", "admin.one@example.com", "admin-password-123", Admin),
    }
    accounts_by_role: dict[str, dict[str, int | str]] = {
        "student": {"id": student["id"], "email": "student.one@example.com", "password": "student-password-123"}
    }
    for role, (name, email, password, model) in account_data.items():
        with SessionLocal() as db:
            user = model(name=name, email=email, password_hash=hash_password(password))
            db.add(user)
            db.commit()
            db.refresh(user)
            user_id = user.id

        accounts_by_role[role] = {"id": user_id, "email": email, "password": password}

    for role, account in accounts_by_role.items():
        login_response = client.post(
            "/api/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        assert login_response.status_code == 200
        account["token"] = login_response.json()["access_token"]
    return accounts_by_role


def _headers(accounts: dict[str, dict[str, int | str]], role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {accounts[role]['token']}"}


def _enroll_student(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    student_id: int,
) -> None:
    response = client.post(
        "/api/attendance/enrollments",
        headers=_headers(accounts, "faculty"),
        json={"student_id": student_id, "subject": "Mathematics", "class_name": "CSE-A"},
    )
    assert response.status_code == 201


def _create_session(
    faculty_id: int,
    duration_minutes: int = 5,
) -> tuple[int, str]:
    with SessionLocal() as db:
        created = attendance_agent.create_session(
            db,
            AttendanceSessionCreateRequest(
                subject="Mathematics",
                class_name="CSE-A",
                duration_minutes=duration_minutes,
            ),
            faculty_id,
        )
        return created.session.id, created.qr_token


def _expire_session(session_id: int) -> None:
    with SessionLocal() as db:
        attendance_session = db.get(AttendanceSession, session_id)
        assert attendance_session is not None
        attendance_session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()


def test_faculty_and_admin_can_create_qr_sessions_but_students_cannot(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    payload = {
        "subject": "Mathematics",
        "class_name": "CSE-A",
        "duration_minutes": 5,
    }
    faculty_response = client.post(
        "/api/attendance/sessions",
        headers=_headers(accounts, "faculty"),
        json=payload,
    )
    admin_response = client.post(
        "/api/attendance/sessions",
        headers=_headers(accounts, "admin"),
        json=payload,
    )
    student_response = client.post(
        "/api/attendance/sessions",
        headers=_headers(accounts, "student"),
        json=payload,
    )

    assert faculty_response.status_code == 201
    assert admin_response.status_code == 201
    assert faculty_response.json()["id"] != admin_response.json()["id"]
    assert faculty_response.json()["qr_code_data_uri"] != admin_response.json()["qr_code_data_uri"]
    assert student_response.status_code == 403
    qr_data_uri = faculty_response.json()["qr_code_data_uri"]
    assert qr_data_uri.startswith("data:image/png;base64,")
    png = base64.b64decode(qr_data_uri.partition(",")[2])
    assert png.startswith(b"\x89PNG\r\n\x1a\n")


def test_enrollment_rejects_non_students_and_duplicate_enrollments(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    payload = {
        "student_id": accounts["student"]["id"],
        "subject": "Mathematics",
        "class_name": "CSE-A",
    }
    created = client.post(
        "/api/attendance/enrollments",
        headers=_headers(accounts, "faculty"),
        json=payload,
    )
    duplicate = client.post(
        "/api/attendance/enrollments",
        headers=_headers(accounts, "faculty"),
        json=payload,
    )
    faculty_as_student = client.post(
        "/api/attendance/enrollments",
        headers=_headers(accounts, "faculty"),
        json={**payload, "student_id": accounts["faculty"]["id"]},
    )
    student_as_enroller = client.post(
        "/api/attendance/enrollments",
        headers=_headers(accounts, "student"),
        json=payload,
    )

    assert created.status_code == 201
    assert duplicate.status_code == 409
    assert faculty_as_student.status_code == 404
    assert student_as_enroller.status_code == 403


def test_student_marks_attendance_once_and_sees_only_own_history(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    student_id = int(accounts["student"]["id"])
    faculty_id = int(accounts["faculty"]["id"])
    _enroll_student(client, accounts, student_id)
    session_id, qr_token = _create_session(faculty_id)

    marked = client.post(
        "/api/attendance/mark",
        headers=_headers(accounts, "student"),
        json={"qr_token": qr_token},
    )
    faculty_mark = client.post(
        "/api/attendance/mark",
        headers=_headers(accounts, "faculty"),
        json={"qr_token": qr_token},
    )
    duplicate = client.post(
        "/api/attendance/mark",
        headers=_headers(accounts, "student"),
        json={"qr_token": qr_token},
    )
    attempted_as_another_student = client.post(
        "/api/attendance/mark",
        headers=_headers(accounts, "student"),
        json={"qr_token": qr_token, "student_id": accounts["faculty"]["id"]},
    )

    assert marked.status_code == 201
    assert faculty_mark.status_code == 403
    assert marked.json()["session_id"] == session_id
    assert marked.json()["student_id"] == student_id
    assert duplicate.status_code == 409
    assert attempted_as_another_student.status_code == 422

    _expire_session(session_id)
    history = client.get("/api/attendance/me", headers=_headers(accounts, "student"))
    assert history.status_code == 200
    assert len(history.json()["history"]) == 1
    assert history.json()["summaries"][0]["attendance_percentage"] == 100


def test_invalid_expired_and_unenrolled_qr_submissions_are_rejected(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    student_id = int(accounts["student"]["id"])
    faculty_id = int(accounts["faculty"]["id"])
    _enroll_student(client, accounts, student_id)
    expired_session_id, expired_token = _create_session(faculty_id)
    _expire_session(expired_session_id)

    expired = client.post(
        "/api/attendance/mark",
        headers=_headers(accounts, "student"),
        json={"qr_token": expired_token},
    )
    invalid = client.post(
        "/api/attendance/mark",
        headers=_headers(accounts, "student"),
        json={"qr_token": "x" * 40},
    )

    assert expired.status_code == 400
    assert invalid.status_code == 400

    other_student_response = client.post(
        "/api/auth/register",
        json={
            "name": "Student Two",
            "email": "student.two@example.com",
            "password": "student-password-456",
        },
    )
    other_student_login = client.post(
        "/api/auth/login",
        json={"email": "student.two@example.com", "password": "student-password-456"},
    )
    other_student_token = other_student_login.json()["access_token"]
    active_session_id, active_token = _create_session(faculty_id)
    not_enrolled = client.post(
        "/api/attendance/mark",
        headers={"Authorization": f"Bearer {other_student_token}"},
        json={"qr_token": active_token},
    )

    assert other_student_response.status_code == 201
    assert not_enrolled.status_code == 403
    _expire_session(active_session_id)


def test_faculty_report_includes_never_attended_enrolled_students(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    first_student_id = int(accounts["student"]["id"])
    faculty_id = int(accounts["faculty"]["id"])
    _enroll_student(client, accounts, first_student_id)

    second_student_response = client.post(
        "/api/auth/register",
        json={
            "name": "Student Two",
            "email": "student.two@example.com",
            "password": "student-password-456",
        },
    )
    second_student_id = second_student_response.json()["id"]
    _enroll_student(client, accounts, second_student_id)

    session_id, qr_token = _create_session(faculty_id)
    _create_session(faculty_id)
    marked = client.post(
        "/api/attendance/mark",
        headers=_headers(accounts, "student"),
        json={"qr_token": qr_token},
    )
    assert marked.status_code == 201
    _expire_session(session_id)

    report = client.get(
        "/api/attendance/reports",
        headers=_headers(accounts, "faculty"),
        params={"subject": "Mathematics", "class_name": "CSE-A"},
    )
    student_report = client.get(
        "/api/attendance/reports",
        headers=_headers(accounts, "student"),
        params={"subject": "Mathematics", "class_name": "CSE-A"},
    )

    assert report.status_code == 200
    report_data = report.json()
    assert report_data["sessions_held"] == 1
    assert len(report_data["students"]) == 2
    summaries = {item["student_id"]: item for item in report_data["students"]}
    assert summaries[first_student_id]["attendance_percentage"] == 100
    assert summaries[second_student_id]["attendance_percentage"] == 0
    assert student_report.status_code == 403

    session_records = client.get(
        f"/api/attendance/sessions/{session_id}/records",
        headers=_headers(accounts, "faculty"),
    )
    assert session_records.status_code == 200
    assert session_records.json()["records"][0]["student_id"] == first_student_id


def test_sqlite_enforces_attendance_foreign_keys(client: TestClient) -> None:
    with SessionLocal() as db:
        db.add(
            StudentEnrollment(
                student_id=999999,
                subject="Mathematics",
                class_name="CSE-A",
                created_by_id=999998,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
