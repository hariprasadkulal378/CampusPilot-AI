from collections.abc import Iterator

import bcrypt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies import require_roles
from app.core.database import Base, SessionLocal, engine
from app.main import app
from app.models.user import Admin, Faculty, Student, User, UserRole


@pytest.fixture
def test_client() -> Iterator[TestClient]:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as client:
        yield client
    Base.metadata.drop_all(bind=engine)


def test_registration_creates_student_with_bcrypt_hash(test_client: TestClient) -> None:
    response = test_client.post(
        "/api/auth/register",
        json={"name": "A Student", "email": "Student@Example.com", "password": "secure-pass-123"},
    )

    assert response.status_code == 201
    result = response.json()
    assert result["email"] == "student@example.com"
    assert result["role"] == UserRole.STUDENT.value
    assert "password" not in result
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "student@example.com"))
        assert isinstance(user, Student)
        assert user is not None
        assert user.password_hash != "secure-pass-123"
        assert bcrypt.checkpw(b"secure-pass-123", user.password_hash.encode("ascii"))


def test_registration_rejects_role_escalation_and_invalid_passwords(
    test_client: TestClient,
) -> None:
    role_response = test_client.post(
        "/api/auth/register",
        json={
            "name": "A Student",
            "email": "student@example.com",
            "password": "secure-pass-123",
            "role": "admin",
        },
    )
    short_password = test_client.post(
        "/api/auth/register",
        json={"name": "A Student", "email": "student@example.com", "password": "short"},
    )
    overlong_utf8_password = test_client.post(
        "/api/auth/register",
        json={"name": "A Student", "email": "student@example.com", "password": "é" * 40},
    )
    blank_name = test_client.post(
        "/api/auth/register",
        json={"name": "   ", "email": "student@example.com", "password": "secure-pass-123"},
    )

    assert role_response.status_code == 422
    assert short_password.status_code == 422
    assert overlong_utf8_password.status_code == 422
    assert blank_name.status_code == 422


def test_registration_rejects_duplicate_email_case_insensitively(
    test_client: TestClient,
) -> None:
    payload = {"name": "A Student", "email": "student@example.com", "password": "secure-pass-123"}
    assert test_client.post("/api/auth/register", json=payload).status_code == 201

    duplicate = test_client.post(
        "/api/auth/register",
        json={**payload, "email": "STUDENT@example.com"},
    )

    assert duplicate.status_code == 409


def test_login_returns_bearer_token_and_me_returns_current_user(
    test_client: TestClient,
) -> None:
    test_client.post(
        "/api/auth/register",
        json={"name": "A Student", "email": "student@example.com", "password": "secure-pass-123"},
    )
    login_response = test_client.post(
        "/api/auth/login",
        json={"email": "STUDENT@example.com", "password": "secure-pass-123"},
    )

    assert login_response.status_code == 200
    token_data = login_response.json()
    assert token_data["token_type"] == "bearer"
    assert token_data["user"]["role"] == UserRole.STUDENT.value
    me_response = test_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
    )

    assert me_response.status_code == 200
    assert me_response.json()["email"] == "student@example.com"


def test_login_rejects_invalid_password(test_client: TestClient) -> None:
    test_client.post(
        "/api/auth/register",
        json={"name": "A Student", "email": "student@example.com", "password": "secure-pass-123"},
    )

    response = test_client.post(
        "/api/auth/login",
        json={"email": "student@example.com", "password": "incorrect-password"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_me_requires_authentication_and_role_guard_blocks_student(
    test_client: TestClient,
) -> None:
    assert test_client.get("/api/auth/me").status_code == 401

    test_client.post(
        "/api/auth/register",
        json={"name": "A Student", "email": "student@example.com", "password": "secure-pass-123"},
    )
    token_data = test_client.post(
        "/api/auth/login",
        json={"email": "student@example.com", "password": "secure-pass-123"},
    ).json()

    admin_only_app = FastAPI()

    @admin_only_app.get("/admin-only")
    def admin_only(
        current_user: User = Depends(require_roles(UserRole.ADMIN)),
    ) -> dict[str, str]:
        return {"role": current_user.role.value}

    with TestClient(admin_only_app) as client:
        response = client.get(
            "/admin-only",
            headers={"Authorization": f"Bearer {token_data['access_token']}"},
        )

    assert response.status_code == 403


def test_faculty_and_admin_models_support_trusted_provisioning(
    test_client: TestClient,
) -> None:
    with SessionLocal() as db:
        faculty = Faculty(
            name="Provisioned Faculty",
            email="faculty@example.com",
            password_hash=bcrypt.hashpw(b"faculty-pass-123", bcrypt.gensalt()).decode("ascii"),
        )
        admin = Admin(
            name="Provisioned Admin",
            email="admin@example.com",
            password_hash=bcrypt.hashpw(b"admin-pass-123", bcrypt.gensalt()).decode("ascii"),
        )
        db.add_all([faculty, admin])
        db.commit()
        db.refresh(faculty)
        db.refresh(admin)

        assert faculty.role is UserRole.FACULTY
        assert admin.role is UserRole.ADMIN
        assert isinstance(db.scalar(select(User).where(User.email == "faculty@example.com")), Faculty)
