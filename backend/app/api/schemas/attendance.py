from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AttendanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = Field(min_length=1, max_length=120)
    class_name: str = Field(min_length=1, max_length=120)

    @field_validator("subject", "class_name")
    @classmethod
    def values_must_not_be_blank(cls, value: str) -> str:
        normalized_value = value.strip()
        if not normalized_value:
            raise ValueError("Value must contain at least one non-whitespace character")
        return normalized_value


class EnrollmentCreateRequest(AttendanceRequest):
    student_id: int = Field(gt=0)


class EnrollmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    student_id: int
    subject: str
    class_name: str
    created_by_id: int
    created_at: datetime


class AttendanceSessionCreateRequest(AttendanceRequest):
    duration_minutes: int = Field(default=5, ge=1, le=60)


class AttendanceSessionInfo(BaseModel):
    id: int
    subject: str
    class_name: str
    created_at: datetime
    expires_at: datetime


class AttendanceSessionResponse(AttendanceSessionInfo):
    qr_code_data_uri: str


class AttendanceMarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    qr_token: str = Field(min_length=32, max_length=256)


class AttendanceRecordResponse(BaseModel):
    id: int
    session_id: int
    student_id: int
    student_name: str
    marked_at: datetime


class AttendanceHistoryEntry(BaseModel):
    session_id: int
    subject: str
    class_name: str
    marked_at: datetime


class AttendanceSummary(BaseModel):
    student_id: int
    student_name: str
    subject: str
    class_name: str
    sessions_held: int
    sessions_attended: int
    attendance_percentage: float


class AttendanceReportResponse(AttendanceRequest):
    sessions_held: int
    students: list[AttendanceSummary]


class SessionRecordsResponse(BaseModel):
    session: AttendanceSessionInfo
    records: list[AttendanceRecordResponse]


class StudentAttendanceResponse(BaseModel):
    history: list[AttendanceHistoryEntry]
    summaries: list[AttendanceSummary]
