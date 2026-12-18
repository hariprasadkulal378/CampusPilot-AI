from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.agents.attendance import (
    AttendanceSessionNotFound,
    DuplicateAttendance,
    EnrollmentAlreadyExists,
    InvalidOrExpiredQrToken,
    StudentNotEnrolled,
    StudentNotFound,
    attendance_agent,
)
from app.api.dependencies import require_roles
from app.api.schemas.attendance import (
    AttendanceMarkRequest,
    AttendanceRecordResponse,
    AttendanceReportResponse,
    AttendanceSessionInfo,
    AttendanceSessionCreateRequest,
    AttendanceSessionResponse,
    EnrollmentCreateRequest,
    EnrollmentResponse,
    SessionRecordsResponse,
    StudentAttendanceResponse,
)
from app.core.database import get_db
from app.models.user import User, UserRole

router = APIRouter(prefix="/api/attendance", tags=["attendance"])
StaffUser = Annotated[
    User,
    Depends(require_roles(UserRole.FACULTY, UserRole.ADMIN)),
]
StudentUser = Annotated[User, Depends(require_roles(UserRole.STUDENT))]


@router.post(
    "/enrollments",
    response_model=EnrollmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Enroll a student in a subject and class",
)
def enroll_student(
    request: EnrollmentCreateRequest,
    current_user: StaffUser,
    db: Session = Depends(get_db),
) -> EnrollmentResponse:
    try:
        enrollment = attendance_agent.enroll_student(db, request, current_user.id)
    except StudentNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student was not found",
        ) from None
    except EnrollmentAlreadyExists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Student is already enrolled in this subject and class",
        ) from None
    return EnrollmentResponse.model_validate(enrollment)


@router.post(
    "/sessions",
    response_model=AttendanceSessionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a time-limited attendance session and QR code",
)
def create_attendance_session(
    request: AttendanceSessionCreateRequest,
    current_user: StaffUser,
    db: Session = Depends(get_db),
) -> AttendanceSessionResponse:
    created = attendance_agent.create_session(db, request, current_user.id)
    return AttendanceSessionResponse(
        id=created.session.id,
        subject=created.session.subject,
        class_name=created.session.class_name,
        created_at=created.session.created_at,
        expires_at=created.session.expires_at,
        qr_code_data_uri=created.qr_code_data_uri,
    )


@router.post(
    "/mark",
    response_model=AttendanceRecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Mark the authenticated student's attendance using a QR token",
)
def mark_attendance(
    request: AttendanceMarkRequest,
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> AttendanceRecordResponse:
    try:
        record = attendance_agent.mark_attendance(db, request, current_user.id)
    except InvalidOrExpiredQrToken:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="QR token is invalid or expired",
        ) from None
    except StudentNotEnrolled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student is not enrolled in this session's subject and class",
        ) from None
    except DuplicateAttendance:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Attendance has already been recorded for this session",
        ) from None
    return AttendanceRecordResponse(
        id=record.id,
        session_id=record.session_id,
        student_id=record.student_id,
        student_name=current_user.name,
        marked_at=record.marked_at,
    )


@router.get(
    "/sessions/{session_id}/records",
    response_model=SessionRecordsResponse,
    summary="View attendance records for a session",
)
def get_session_records(
    session_id: int,
    _current_user: StaffUser,
    db: Session = Depends(get_db),
) -> SessionRecordsResponse:
    try:
        attendance_session, records = attendance_agent.get_session_records(db, session_id)
    except AttendanceSessionNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attendance session was not found",
        ) from None
    session_response = AttendanceSessionInfo(
        id=attendance_session.id,
        subject=attendance_session.subject,
        class_name=attendance_session.class_name,
        created_at=attendance_session.created_at,
        expires_at=attendance_session.expires_at,
    )
    return SessionRecordsResponse(session=session_response, records=records)


@router.get(
    "/reports",
    response_model=AttendanceReportResponse,
    summary="View enrolled students' attendance percentages for a subject and class",
)
def get_attendance_report(
    _current_user: StaffUser,
    subject: Annotated[str, Query(min_length=1, max_length=120)],
    class_name: Annotated[str, Query(min_length=1, max_length=120)],
    db: Session = Depends(get_db),
) -> AttendanceReportResponse:
    normalized_subject = subject.strip()
    normalized_class_name = class_name.strip()
    if not normalized_subject or not normalized_class_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Subject and class name must not be blank",
        )
    sessions_held, students = attendance_agent.get_subject_report(
        db,
        normalized_subject,
        normalized_class_name,
    )
    return AttendanceReportResponse(
        subject=normalized_subject,
        class_name=normalized_class_name,
        sessions_held=sessions_held,
        students=students,
    )


@router.get(
    "/me",
    response_model=StudentAttendanceResponse,
    summary="View the authenticated student's attendance history and percentages",
)
def get_my_attendance(
    current_user: StudentUser,
    db: Session = Depends(get_db),
) -> StudentAttendanceResponse:
    history, summaries = attendance_agent.get_student_attendance(db, current_user.id)
    return StudentAttendanceResponse(history=history, summaries=summaries)
