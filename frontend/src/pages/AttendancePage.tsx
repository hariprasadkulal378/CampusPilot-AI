import { useEffect, useState, type FormEvent } from "react";

import { api } from "../api/client";
import { EmptyState, ErrorCallout, formatDate, formatPercent, PageHeader, Panel, StatusPill } from "../components/ui";
import type {
  AttendanceReport,
  AttendanceSession,
  SessionRecords,
  StudentAttendance,
  User,
} from "../types/api";

export function AttendancePage({
  user,
  token,
  notify,
}: {
  user: User;
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  return user.role === "student"
    ? <StudentAttendancePage token={token} notify={notify} />
    : <StaffAttendancePage token={token} notify={notify} />;
}

function StudentAttendancePage({
  token,
  notify,
}: {
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  const [data, setData] = useState<StudentAttendance | null>(null);
  const [loading, setLoading] = useState(true);
  const [qrToken, setQrToken] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function load() {
    setLoading(true);
    try {
      setData(await api.get<StudentAttendance>("/attendance/me", token));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load attendance.", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // Load once per authenticated session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function markAttendance(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    try {
      await api.post("/attendance/mark", { qr_token: qrToken.trim() }, token);
      setQrToken("");
      notify("Attendance recorded successfully.", "success");
      await load();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Attendance could not be recorded.", "error");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="STUDENT SERVICES"
        title="Attendance"
        description="Review your verified attendance history or check in with a time-limited QR token."
        action={<button className="button button-secondary" onClick={() => void load()} type="button">Refresh</button>}
      />
      <div className="content-grid">
        <Panel title="Mark attendance" description="Scan the Faculty QR code with your phone and enter its token here.">
          <form className="form-grid" onSubmit={markAttendance}>
            <label className="field field-span">
              <span>QR attendance token</span>
              <input
                autoComplete="off"
                maxLength={256}
                minLength={32}
                onChange={(event) => setQrToken(event.target.value)}
                placeholder="Paste the token decoded from the classroom QR"
                required
                value={qrToken}
              />
            </label>
            <p className="field-help field-span">
              Tokens are validated by the backend and expire automatically. Duplicate submissions are rejected.
            </p>
            <div className="field-span">
              <button className="button button-primary" disabled={submitting || qrToken.trim().length < 32} type="submit">
                {submitting ? "Submitting…" : "Mark attendance"}
              </button>
            </div>
          </form>
        </Panel>

        <Panel title="Subject summaries" description="Percentages are calculated from completed eligible sessions.">
          {loading ? <div className="skeleton-line" /> : null}
          {!loading && data?.summaries.length === 0 ? (
            <EmptyState title="No attendance summaries" description="Your enrolled subjects will appear here after Faculty adds you to a roster." />
          ) : null}
          {!loading && data && data.summaries.length > 0 ? (
            <div className="table-scroll">
              <table>
                <thead><tr><th>Subject</th><th>Class</th><th>Attended</th><th>Percentage</th></tr></thead>
                <tbody>
                  {data.summaries.map((summary) => (
                    <tr key={`${summary.subject}-${summary.class_name}`}>
                      <td><strong>{summary.subject}</strong></td>
                      <td>{summary.class_name}</td>
                      <td>{summary.sessions_attended} / {summary.sessions_held}</td>
                      <td><span className="percentage-value">{formatPercent(summary.attendance_percentage)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </Panel>
      </div>
      <Panel
        title="Attendance history"
        description="Records returned for your authenticated Student account."
        className="spaced-panel"
      >
        {loading ? <div className="skeleton-line" /> : null}
        {!loading && data?.history.length === 0 ? (
          <EmptyState title="No marked attendance yet" description="Successful QR check-ins will appear here." />
        ) : null}
        {!loading && data && data.history.length > 0 ? (
          <div className="table-scroll">
            <table>
              <thead><tr><th>Subject</th><th>Class</th><th>Session</th><th>Marked at</th><th>Status</th></tr></thead>
              <tbody>
                {data.history.map((entry) => (
                  <tr key={`${entry.session_id}-${entry.marked_at}`}>
                    <td>{entry.subject}</td>
                    <td>{entry.class_name}</td>
                    <td>#{entry.session_id}</td>
                    <td>{formatDate(entry.marked_at)}</td>
                    <td><StatusPill status="completed" /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Panel>
    </>
  );
}

function StaffAttendancePage({
  token,
  notify,
}: {
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  const [subject, setSubject] = useState("");
  const [className, setClassName] = useState("");
  const [duration, setDuration] = useState(5);
  const [studentId, setStudentId] = useState("");
  const [createdSession, setCreatedSession] = useState<AttendanceSession | null>(null);
  const [report, setReport] = useState<AttendanceReport | null>(null);
  const [records, setRecords] = useState<SessionRecords | null>(null);
  const [busy, setBusy] = useState(false);

  async function createSession(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      const session = await api.post<AttendanceSession>(
        "/attendance/sessions",
        { subject: subject.trim(), class_name: className.trim(), duration_minutes: duration },
        token,
      );
      setCreatedSession(session);
      setRecords(null);
      notify("QR attendance session created.", "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not create attendance session.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function enrollStudent(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      await api.post("/attendance/enrollments", {
        student_id: Number(studentId),
        subject: subject.trim(),
        class_name: className.trim(),
      }, token);
      setStudentId("");
      notify("Student enrolled in this subject and class.", "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not enroll this Student.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function loadReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      const query = new URLSearchParams({ subject: subject.trim(), class_name: className.trim() });
      setReport(await api.get<AttendanceReport>(`/attendance/reports?${query}`, token));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load attendance report.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function loadRecords() {
    if (!createdSession) return;
    setBusy(true);
    try {
      setRecords(await api.get<SessionRecords>(`/attendance/sessions/${createdSession.id}/records`, token));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load session records.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="ATTENDANCE MANAGEMENT"
        title="Attendance operations"
        description="Enroll students, issue expiring QR sessions and view verified attendance reports."
      />
      <div className="content-grid content-grid-three">
        <Panel title="Create QR session" description="The QR token is time-limited and validated by the backend.">
          <form className="form-stack" onSubmit={createSession}>
            <label className="field"><span>Subject</span><input maxLength={120} onChange={(event) => setSubject(event.target.value)} required value={subject} /></label>
            <label className="field"><span>Class</span><input maxLength={120} onChange={(event) => setClassName(event.target.value)} required value={className} /></label>
            <label className="field"><span>QR duration (minutes)</span><input max={60} min={1} onChange={(event) => setDuration(Number(event.target.value))} required type="number" value={duration} /></label>
            <button className="button button-primary" disabled={busy} type="submit">{busy ? "Creating…" : "Create attendance session"}</button>
          </form>
        </Panel>
        <Panel title="Enroll a Student" description="Use the Student's database ID from their account registration.">
          <form className="form-stack" onSubmit={enrollStudent}>
            <label className="field"><span>Student ID</span><input min={1} onChange={(event) => setStudentId(event.target.value)} required type="number" value={studentId} /></label>
            <label className="field"><span>Subject</span><input maxLength={120} onChange={(event) => setSubject(event.target.value)} required value={subject} /></label>
            <label className="field"><span>Class</span><input maxLength={120} onChange={(event) => setClassName(event.target.value)} required value={className} /></label>
            <button className="button button-secondary" disabled={busy || !studentId} type="submit">Add to roster</button>
          </form>
        </Panel>
        <Panel title="Attendance report" description="Report includes enrolled students with zero attendance.">
          <form className="form-stack" onSubmit={loadReport}>
            <label className="field"><span>Subject</span><input maxLength={120} onChange={(event) => setSubject(event.target.value)} required value={subject} /></label>
            <label className="field"><span>Class</span><input maxLength={120} onChange={(event) => setClassName(event.target.value)} required value={className} /></label>
            <button className="button button-secondary" disabled={busy} type="submit">Load report</button>
          </form>
        </Panel>
      </div>

      {createdSession ? (
        <Panel
          title={`QR session #${createdSession.id}`}
          description={`${createdSession.subject} · ${createdSession.class_name} · Expires ${formatDate(createdSession.expires_at)}`}
          className="spaced-panel"
          action={<button className="button button-secondary button-small" disabled={busy} onClick={() => void loadRecords()} type="button">View marked records</button>}
        >
          <div className="qr-session">
            {createdSession.qr_code_data_uri ? (
              <>
                <a className="qr-image-link" download={`campuspilot-attendance-${createdSession.id}.png`} href={createdSession.qr_code_data_uri}>
                  <img alt={`Attendance QR code for session ${createdSession.id}`} className="attendance-qr" src={createdSession.qr_code_data_uri} />
                </a>
                <div>
                  <strong>Display this QR for students to scan</strong>
                  <p className="muted">The QR contains the secure token. Do not share it after the expiry time.</p>
                  <a className="text-link" download={`campuspilot-attendance-${createdSession.id}.png`} href={createdSession.qr_code_data_uri}>Download QR image</a>
                </div>
              </>
            ) : <ErrorCallout>The backend did not return a QR image for this session.</ErrorCallout>}
          </div>
          {records ? <RecordsTable data={records} /> : null}
        </Panel>
      ) : null}

      {report ? (
        <Panel title={`${report.subject} · ${report.class_name}`} description={`${report.sessions_held} completed attendance sessions`} className="spaced-panel">
          {report.students.length === 0 ? (
            <EmptyState title="No enrolled students" description="There are no roster entries for this subject and class." />
          ) : (
            <div className="table-scroll">
              <table>
                <thead><tr><th>Student</th><th>ID</th><th>Attended</th><th>Sessions held</th><th>Attendance</th></tr></thead>
                <tbody>{report.students.map((item) => (
                  <tr key={item.student_id}>
                    <td><strong>{item.student_name}</strong></td><td>{item.student_id}</td>
                    <td>{item.sessions_attended}</td><td>{item.sessions_held}</td>
                    <td><span className="percentage-value">{formatPercent(item.attendance_percentage)}</span></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
        </Panel>
      ) : null}
    </>
  );
}

function RecordsTable({ data }: { data: SessionRecords }) {
  return (
    <div className="records-block">
      <h3>Marked records · {data.records.length}</h3>
      {data.records.length === 0 ? (
        <EmptyState title="No submissions yet" description="Verified QR submissions will appear here." />
      ) : (
        <div className="table-scroll">
          <table>
            <thead><tr><th>Student</th><th>ID</th><th>Marked at</th></tr></thead>
            <tbody>{data.records.map((record) => (
              <tr key={record.id}><td>{record.student_name}</td><td>{record.student_id}</td><td>{formatDate(record.marked_at)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}
