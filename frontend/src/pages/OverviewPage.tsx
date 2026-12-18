import { useEffect, useState } from "react";

import { api } from "../api/client";
import { EmptyState, ErrorCallout, PageHeader, Panel, StatCard } from "../components/ui";
import type {
  ClassroomSession,
  DepartmentNotification,
  StudentAttendance,
  StudyMaterial,
  User,
} from "../types/api";

type ViewKey = "overview" | "attendance" | "academic" | "materials" | "classroom" | "coordinator" | "notifications";

export function OverviewPage({
  user,
  token,
  onNavigate,
}: {
  user: User;
  token: string;
  onNavigate: (view: ViewKey) => void;
}) {
  const [health, setHealth] = useState("Checking");
  const [sessionCount, setSessionCount] = useState<number | null>(null);
  const [materialCount, setMaterialCount] = useState<number | null>(null);
  const [attendance, setAttendance] = useState<StudentAttendance | null>(null);
  const [unreadNotifications, setUnreadNotifications] = useState<number | null>(null);
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let active = true;
    async function load() {
      const results = await Promise.allSettled([
        api.health(),
        api.get<{ sessions: ClassroomSession[] }>("/classroom/sessions", token),
        api.get<StudyMaterial[]>("/academic/materials", token),
        user.role === "student"
          ? api.get<StudentAttendance>("/attendance/me", token)
          : Promise.resolve(null),
        user.role === "admin"
          ? api.get<{ notifications: DepartmentNotification[] }>("/classroom/notifications", token)
          : Promise.resolve(null),
      ]);
      if (!active) return;
      const [healthResult, sessionsResult, materialsResult, attendanceResult, notificationsResult] = results;
      if (healthResult.status === "fulfilled") {
        setHealth(healthResult.value.status === "ok" ? "Operational" : healthResult.value.status);
      } else {
        setHealth("Unavailable");
        setLoadError(healthResult.reason instanceof Error ? healthResult.reason.message : "Health check failed.");
      }
      if (sessionsResult.status === "fulfilled") setSessionCount(sessionsResult.value.sessions.length);
      if (materialsResult.status === "fulfilled") setMaterialCount(materialsResult.value.length);
      if (attendanceResult.status === "fulfilled" && attendanceResult.value) {
        setAttendance(attendanceResult.value);
      }
      if (notificationsResult.status === "fulfilled" && notificationsResult.value) {
        setUnreadNotifications(
          notificationsResult.value.notifications.filter((item) => item.read_at === null).length,
        );
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, [token, user.role]);

  const roleTitle = user.role === "student"
    ? "Your learning, in one place"
    : user.role === "faculty"
      ? "Teaching tools, connected"
      : "Campus operations overview";

  return (
    <>
      <PageHeader
        eyebrow={`${user.role.toUpperCase()} WORKSPACE`}
        title={`Good day, ${user.name.split(" ")[0]}`}
        description={roleTitle}
      />
      {loadError ? <ErrorCallout>{loadError}</ErrorCallout> : null}
      <div className="stat-grid">
        <StatCard
          label="Backend status"
          value={health}
          detail="Live FastAPI health check"
          tone={health === "Operational" ? "green" : "amber"}
        />
        <StatCard
          label={user.role === "student" ? "Enrolled sessions" : "Classroom sessions"}
          value={sessionCount ?? "—"}
          detail="Returned by the classroom API"
        />
        <StatCard
          label="Study materials"
          value={materialCount ?? "—"}
          detail="Indexed materials available"
          tone="green"
        />
        {user.role === "student" ? (
          <StatCard
            label="Attendance subjects"
            value={attendance?.summaries.length ?? "—"}
            detail="Your enrolled subject summaries"
            tone="amber"
          />
        ) : user.role === "admin" ? (
          <StatCard
            label="Unread notifications"
            value={unreadNotifications ?? "—"}
            detail="Department completion updates"
            tone="amber"
          />
        ) : (
          <StatCard
            label="Workspace role"
            value="Faculty"
            detail="Authorized teaching operations"
            tone="amber"
          />
        )}
      </div>

      <div className="content-grid content-grid-wide">
        <Panel
          title="Start with a task"
          description="Open a workspace module to work with live campus data."
          className="quick-panel"
        >
          <div className="quick-actions">
            {user.role === "student" ? (
              <>
                <button className="quick-action" onClick={() => onNavigate("attendance")} type="button">
                  <span className="quick-icon">AT</span>
                  <span><strong>Check attendance</strong><small>History and QR check-in</small></span>
                  <span className="arrow">→</span>
                </button>
                <button className="quick-action" onClick={() => onNavigate("academic")} type="button">
                  <span className="quick-icon">AI</span>
                  <span><strong>Ask a study question</strong><small>Grounded answers and practice</small></span>
                  <span className="arrow">→</span>
                </button>
                <button className="quick-action" onClick={() => onNavigate("classroom")} type="button">
                  <span className="quick-icon">CL</span>
                  <span><strong>Join a classroom</strong><small>Lessons, questions and quizzes</small></span>
                  <span className="arrow">→</span>
                </button>
              </>
            ) : (
              <>
                <button className="quick-action" onClick={() => onNavigate("attendance")} type="button">
                  <span className="quick-icon">AT</span>
                  <span><strong>Attendance tools</strong><small>Sessions, enrollment and reports</small></span>
                  <span className="arrow">→</span>
                </button>
                <button className="quick-action" onClick={() => onNavigate("materials")} type="button">
                  <span className="quick-icon">PDF</span>
                  <span><strong>Study materials</strong><small>Upload and manage indexed PDFs</small></span>
                  <span className="arrow">→</span>
                </button>
                <button className="quick-action" onClick={() => onNavigate("classroom")} type="button">
                  <span className="quick-icon">CL</span>
                  <span><strong>Classroom management</strong><small>Schedules, quizzes and reports</small></span>
                  <span className="arrow">→</span>
                </button>
              </>
            )}
            <button className="quick-action" onClick={() => onNavigate("coordinator")} type="button">
              <span className="quick-icon">AG</span>
              <span><strong>Open the agent coordinator</strong><small>Route a task across campus agents</small></span>
              <span className="arrow">→</span>
            </button>
          </div>
        </Panel>

        <Panel title="CampusPilot agents" description="Real workflows connected to the FastAPI services.">
          <div className="agent-summary-list">
            <div><span className="agent-status-dot" /><span><strong>Attendance Management</strong><small>QR sessions and attendance reports</small></span></div>
            <div><span className="agent-status-dot" /><span><strong>Academic Assistance</strong><small>Material-grounded answers and quizzes</small></span></div>
            <div><span className="agent-status-dot" /><span><strong>Multilingual Communication</strong><small>English, Kannada and Hindi</small></span></div>
            <div><span className="agent-status-dot" /><span><strong>Autonomous Classroom</strong><small>Sessions, participation and lessons</small></span></div>
            <div><span className="agent-status-dot coordinator-dot" /><span><strong>Central Coordinator</strong><small>LangGraph task routing</small></span></div>
          </div>
        </Panel>
      </div>

      {user.role === "student" && attendance && attendance.summaries.length === 0 ? (
        <Panel title="Attendance starts with enrollment" className="spaced-panel">
          <EmptyState
            title="No enrolled subjects yet"
            description="Ask your Faculty to add you to a subject and class roster."
          />
        </Panel>
      ) : null}
      {user.role === "student" ? (
        <Panel title="Your campus account" className="spaced-panel">
          <div className="account-reference">
            <span className="account-id-label">STUDENT ID</span>
            <strong>{user.id}</strong>
            <p className="muted">Share this ID with Faculty when they enroll you in a subject and class.</p>
          </div>
        </Panel>
      ) : null}
    </>
  );
}
