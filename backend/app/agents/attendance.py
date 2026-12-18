import base64
import hashlib
import io
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import qrcode
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas.attendance import (
    AttendanceHistoryEntry,
    AttendanceMarkRequest,
    AttendanceRecordResponse,
    AttendanceSessionCreateRequest,
    AttendanceSummary,
    EnrollmentCreateRequest,
)
from app.models.attendance import AttendanceRecord, AttendanceSession, StudentEnrollment
from app.models.user import Student, User


class StudentNotFound(Exception):
    pass


class EnrollmentAlreadyExists(Exception):
    pass


class AttendanceSessionNotFound(Exception):
    pass


class InvalidOrExpiredQrToken(Exception):
    pass


class StudentNotEnrolled(Exception):
    pass


class DuplicateAttendance(Exception):
    pass


@dataclass(frozen=True)
class CreatedAttendanceSession:
    session: AttendanceSession
    qr_code_data_uri: str
    qr_token: str


class AttendanceManagementAgent:
    def enroll_student(
        self,
        db: Session,
        request: EnrollmentCreateRequest,
        created_by_id: int,
    ) -> StudentEnrollment:
        student = db.get(User, request.student_id)
        if not isinstance(student, Student):
            raise StudentNotFound

        enrollment = StudentEnrollment(
            student_id=student.id,
            subject=request.subject,
            class_name=request.class_name,
            created_by_id=created_by_id,
            created_at=datetime.now(UTC),
        )
        db.add(enrollment)
        try:
            db.commit()
        except IntegrityError as error:
            db.rollback()
            existing_enrollment = db.scalar(
                select(StudentEnrollment).where(
                    StudentEnrollment.student_id == student.id,
                    StudentEnrollment.subject == request.subject,
                    StudentEnrollment.class_name == request.class_name,
                )
            )
            if existing_enrollment is not None:
                raise EnrollmentAlreadyExists from error
            raise

        db.refresh(enrollment)
        return enrollment

    def create_session(
        self,
        db: Session,
        request: AttendanceSessionCreateRequest,
        created_by_id: int,
    ) -> CreatedAttendanceSession:
        now = datetime.now(UTC)
        token = secrets.token_urlsafe(32)
        attendance_session = AttendanceSession(
            subject=request.subject,
            class_name=request.class_name,
            created_by_id=created_by_id,
            qr_token_hash=self._hash_qr_token(token),
            created_at=now,
            expires_at=now + timedelta(minutes=request.duration_minutes),
        )
        qr_code_data_uri = self._create_qr_data_uri(token)
        db.add(attendance_session)
        db.commit()
        db.refresh(attendance_session)
        return CreatedAttendanceSession(attendance_session, qr_code_data_uri, token)

    def mark_attendance(
        self,
        db: Session,
        request: AttendanceMarkRequest,
        student_id: int,
    ) -> AttendanceRecord:
        token_hash = self._hash_qr_token(request.qr_token)
        attendance_session = db.scalar(
            select(AttendanceSession).where(AttendanceSession.qr_token_hash == token_hash)
        )
        if attendance_session is None or self._is_expired(attendance_session.expires_at):
            raise InvalidOrExpiredQrToken

        enrollment = db.scalar(
            select(StudentEnrollment).where(
                StudentEnrollment.student_id == student_id,
                StudentEnrollment.subject == attendance_session.subject,
                StudentEnrollment.class_name == attendance_session.class_name,
            )
        )
        if enrollment is None or self._as_utc(enrollment.created_at) > self._as_utc(
            attendance_session.created_at
        ):
            raise StudentNotEnrolled

        record = AttendanceRecord(
            session_id=attendance_session.id,
            student_id=student_id,
            marked_at=datetime.now(UTC),
        )
        db.add(record)
        try:
            db.commit()
        except IntegrityError as error:
            db.rollback()
            existing_record = db.scalar(
                select(AttendanceRecord).where(
                    AttendanceRecord.session_id == attendance_session.id,
                    AttendanceRecord.student_id == student_id,
                )
            )
            if existing_record is not None:
                raise DuplicateAttendance from error
            raise

        db.refresh(record)
        return record

    def get_session_records(
        self,
        db: Session,
        session_id: int,
    ) -> tuple[AttendanceSession, list[AttendanceRecordResponse]]:
        attendance_session = db.get(AttendanceSession, session_id)
        if attendance_session is None:
            raise AttendanceSessionNotFound

        rows = db.execute(
            select(AttendanceRecord, User.name)
            .join(User, User.id == AttendanceRecord.student_id)
            .where(AttendanceRecord.session_id == session_id)
            .order_by(AttendanceRecord.marked_at)
        ).all()
        records = [
            AttendanceRecordResponse(
                id=record.id,
                session_id=record.session_id,
                student_id=record.student_id,
                student_name=student_name,
                marked_at=record.marked_at,
            )
            for record, student_name in rows
        ]
        return attendance_session, records

    def get_subject_report(
        self,
        db: Session,
        subject: str,
        class_name: str,
    ) -> tuple[int, list[AttendanceSummary]]:
        enrollments = list(
            db.scalars(
                select(StudentEnrollment).where(
                    StudentEnrollment.subject == subject,
                    StudentEnrollment.class_name == class_name,
                )
            )
        )
        sessions = list(
            db.scalars(
                select(AttendanceSession).where(
                    AttendanceSession.subject == subject,
                    AttendanceSession.class_name == class_name,
                )
            )
        )
        completed_sessions = [
            session for session in sessions if self._is_expired(session.expires_at)
        ]
        records = self._records_for_sessions(db, completed_sessions)
        summaries = [
            self._build_summary(db, enrollment, completed_sessions, records)
            for enrollment in enrollments
        ]
        summaries.sort(key=lambda summary: (summary.student_name.casefold(), summary.student_id))
        return len(completed_sessions), summaries

    def get_student_attendance(
        self,
        db: Session,
        student_id: int,
    ) -> tuple[list[AttendanceHistoryEntry], list[AttendanceSummary]]:
        enrollments = list(
            db.scalars(
                select(StudentEnrollment)
                .where(StudentEnrollment.student_id == student_id)
                .order_by(StudentEnrollment.subject, StudentEnrollment.class_name)
            )
        )
        pair_conditions = [
            and_(
                AttendanceSession.subject == enrollment.subject,
                AttendanceSession.class_name == enrollment.class_name,
            )
            for enrollment in enrollments
        ]
        sessions = (
            list(
                db.scalars(
                    select(AttendanceSession).where(or_(*pair_conditions))
                )
            )
            if pair_conditions
            else []
        )
        completed_sessions = [
            session for session in sessions if self._is_expired(session.expires_at)
        ]
        records = self._records_for_sessions(db, completed_sessions)
        summaries = [
            self._build_summary(db, enrollment, completed_sessions, records)
            for enrollment in enrollments
        ]

        history_rows = db.execute(
            select(AttendanceRecord, AttendanceSession)
            .join(AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id)
            .where(AttendanceRecord.student_id == student_id)
            .order_by(AttendanceRecord.marked_at.desc())
        ).all()
        history = [
            AttendanceHistoryEntry(
                session_id=record.session_id,
                subject=session.subject,
                class_name=session.class_name,
                marked_at=record.marked_at,
            )
            for record, session in history_rows
        ]
        return history, summaries

    def _records_for_sessions(
        self,
        db: Session,
        sessions: list[AttendanceSession],
    ) -> list[AttendanceRecord]:
        session_ids = [session.id for session in sessions]
        if not session_ids:
            return []
        return list(
            db.scalars(
                select(AttendanceRecord).where(AttendanceRecord.session_id.in_(session_ids))
            )
        )

    def _build_summary(
        self,
        db: Session,
        enrollment: StudentEnrollment,
        sessions: list[AttendanceSession],
        records: list[AttendanceRecord],
    ) -> AttendanceSummary:
        eligible_sessions = [
            session
            for session in sessions
            if self._as_utc(session.created_at) >= self._as_utc(enrollment.created_at)
        ]
        eligible_session_ids = {session.id for session in eligible_sessions}
        attended_session_ids = {
            record.session_id
            for record in records
            if record.student_id == enrollment.student_id
            and record.session_id in eligible_session_ids
        }
        student = db.get(User, enrollment.student_id)
        if student is None:
            raise StudentNotFound
        sessions_held = len(eligible_session_ids)
        sessions_attended = len(attended_session_ids)
        attendance_percentage = (
            round(sessions_attended * 100 / sessions_held, 2) if sessions_held else 0.0
        )
        return AttendanceSummary(
            student_id=enrollment.student_id,
            student_name=student.name,
            subject=enrollment.subject,
            class_name=enrollment.class_name,
            sessions_held=sessions_held,
            sessions_attended=sessions_attended,
            attendance_percentage=attendance_percentage,
        )

    @staticmethod
    def _hash_qr_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _create_qr_data_uri(token: str) -> str:
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=8,
            border=4,
        )
        qr.add_data(token)
        qr.make(fit=True)
        image = qr.make_image(fill_color="black", back_color="white")
        image_buffer = io.BytesIO()
        image.save(image_buffer, format="PNG")
        encoded_image = base64.b64encode(image_buffer.getvalue()).decode("ascii")
        return f"data:image/png;base64,{encoded_image}"

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def _is_expired(self, expires_at: datetime) -> bool:
        return self._as_utc(expires_at) <= datetime.now(UTC)


attendance_agent = AttendanceManagementAgent()
