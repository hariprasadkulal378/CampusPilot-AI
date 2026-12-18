from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas.auth import LoginRequest, RegisterRequest
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import Student, User


class EmailAlreadyRegistered(Exception):
    pass


def register_student(db: Session, request: RegisterRequest) -> Student:
    email = str(request.email).strip().lower()
    existing_user = db.scalar(select(User).where(func.lower(User.email) == email))
    if existing_user is not None:
        raise EmailAlreadyRegistered

    student = Student(
        name=request.name,
        email=email,
        password_hash=hash_password(request.password),
    )
    db.add(student)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        existing_user = db.scalar(select(User).where(func.lower(User.email) == email))
        if existing_user is not None:
            raise EmailAlreadyRegistered from error
        raise

    db.refresh(student)
    return student


def authenticate_user(db: Session, request: LoginRequest) -> tuple[User, str] | None:
    email = str(request.email).strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    if user is None or not user.is_active or not verify_password(request.password, user.password_hash):
        return None

    return user, create_access_token(str(user.id))
