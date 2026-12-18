import { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError, api } from "./api/client";
import { AuthScreen } from "./components/AuthScreen";
import { AttendancePage } from "./pages/AttendancePage";
import { AcademicPage } from "./pages/AcademicPage";
import { ClassroomPage } from "./pages/ClassroomPage";
import { CoordinatorPage } from "./pages/CoordinatorPage";
import { MaterialsPage } from "./pages/MaterialsPage";
import { NotificationsPage } from "./pages/NotificationsPage";
import { OverviewPage } from "./pages/OverviewPage";
import type { User, UserRole } from "./types/api";

type ViewKey =
  | "overview"
  | "attendance"
  | "academic"
  | "materials"
  | "classroom"
  | "coordinator"
  | "notifications";
type NoticeKind = "success" | "error" | "info";
interface AuthSession {
  token: string;
  user: User;
}

const SESSION_KEY = "campuspilot.session";

const viewInfo: Record<ViewKey, { title: string; icon: string }> = {
  overview: { title: "Overview", icon: "OV" },
  attendance: { title: "Attendance", icon: "AT" },
  academic: { title: "Study assistant", icon: "AI" },
  materials: { title: "Study materials", icon: "PDF" },
  classroom: { title: "Classroom", icon: "CL" },
  coordinator: { title: "Agent coordinator", icon: "AG" },
  notifications: { title: "Notifications", icon: "NT" },
};

function isExpired(token: string): boolean {
  try {
    const encodedPayload = token.split(".")[1];
    if (!encodedPayload) return true;
    const normalized = encodedPayload.replace(/-/g, "+").replace(/_/g, "/");
    const claims = JSON.parse(window.atob(normalized)) as { exp?: number };
    return typeof claims.exp !== "number" || claims.exp * 1000 <= Date.now();
  } catch {
    return true;
  }
}

function restoreSession(): AuthSession | null {
  try {
    const stored = sessionStorage.getItem(SESSION_KEY);
    if (!stored) return null;
    const parsed = JSON.parse(stored) as AuthSession;
    if (!parsed.token || isExpired(parsed.token)) {
      sessionStorage.removeItem(SESSION_KEY);
      return null;
    }
    return parsed;
  } catch {
    sessionStorage.removeItem(SESSION_KEY);
    return null;
  }
}

function navigationFor(role: UserRole): ViewKey[] {
  if (role === "student") {
    return ["overview", "attendance", "academic", "classroom", "coordinator"];
  }
  if (role === "faculty") {
    return ["overview", "attendance", "materials", "classroom", "coordinator"];
  }
  return ["overview", "attendance", "materials", "classroom", "coordinator", "notifications"];
}

function roleLabel(role: UserRole): string {
  return role.charAt(0).toUpperCase() + role.slice(1);
}

function App() {
  const [session, setSession] = useState<AuthSession | null>(restoreSession);
  const [activeView, setActiveView] = useState<ViewKey>("overview");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [notice, setNotice] = useState<{ message: string; kind: NoticeKind } | null>(null);

  const notify = useCallback((message: string, kind: NoticeKind = "info") => {
    setNotice({ message, kind });
  }, []);

  const navigation = useMemo(
    () => session ? navigationFor(session.user.role) : [],
    [session],
  );

  useEffect(() => {
    if (!notice) return;
    const timeout = window.setTimeout(() => setNotice(null), 5200);
    return () => window.clearTimeout(timeout);
  }, [notice]);

  useEffect(() => {
    function handleExpired() {
      sessionStorage.removeItem(SESSION_KEY);
      setSession(null);
      setActiveView("overview");
      notify("Your session expired. Please sign in again.", "error");
    }
    window.addEventListener("campuspilot:auth-expired", handleExpired);
    return () => window.removeEventListener("campuspilot:auth-expired", handleExpired);
  }, [notify]);

  useEffect(() => {
    if (!session) return;
    let active = true;
    if (isExpired(session.token)) {
      sessionStorage.removeItem(SESSION_KEY);
      setSession(null);
      notify("Your session expired. Please sign in again.", "error");
      return;
    }
    api.get<User>("/auth/me", session.token)
      .then((user) => {
        if (!active) return;
        const renewedSession = { ...session, user };
        sessionStorage.setItem(SESSION_KEY, JSON.stringify(renewedSession));
        setSession(renewedSession);
      })
      .catch((error: unknown) => {
        if (active && !(error instanceof ApiError && error.status === 401)) {
          notify(error instanceof Error ? error.message : "Could not verify your account.", "error");
        }
      });
    return () => {
      active = false;
    };
  }, [session?.token, notify]);

  useEffect(() => {
    setActiveView("overview");
  }, [session?.user.role]);

  function authenticate(value: AuthSession) {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify(value));
    setSession(value);
    setActiveView("overview");
  }

  function logout() {
    sessionStorage.removeItem(SESSION_KEY);
    setSession(null);
    setActiveView("overview");
    setMobileNavOpen(false);
    notify("You have been signed out.", "info");
  }

  function navigate(view: ViewKey) {
    setActiveView(view);
    setMobileNavOpen(false);
  }

  if (!session) {
    return (
      <>
        <AuthScreen onAuthenticated={authenticate} notify={notify} />
        {notice ? <Toast kind={notice.kind} message={notice.message} onDismiss={() => setNotice(null)} /> : null}
      </>
    );
  }

  const { user, token } = session;
  const activeTitle = viewInfo[activeView].title;

  return (
    <div className="app-shell">
      {mobileNavOpen ? <button aria-label="Close navigation" className="mobile-nav-scrim" onClick={() => setMobileNavOpen(false)} type="button" /> : null}
      <aside className={mobileNavOpen ? "sidebar sidebar-open" : "sidebar"}>
        <div className="sidebar-brand">
          <span className="brand-mark">C</span>
          <span>CampusPilot <strong>AI</strong></span>
          <button aria-label="Close menu" className="icon-button mobile-close" onClick={() => setMobileNavOpen(false)} type="button">×</button>
        </div>
        <div className="workspace-label">CAMPUS WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          {navigation.map((view) => (
            <button
              aria-current={activeView === view ? "page" : undefined}
              className={activeView === view ? "nav-item nav-item-active" : "nav-item"}
              key={view}
              onClick={() => navigate(view)}
              type="button"
            >
              <span className="nav-icon">{viewInfo[view].icon}</span>
              <span>{viewInfo[view].title}</span>
              {view === "coordinator" ? <span className="nav-live-dot" /> : null}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-help">
            <span className="help-mark">?</span>
            <span><strong>Need help?</strong><small>Check the API docs at /docs</small></span>
          </div>
          <button className="logout-button" onClick={logout} type="button">
            <span className="logout-icon">↪</span>
            Sign out
          </button>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-left">
            <button aria-label="Open navigation" className="icon-button mobile-menu" onClick={() => setMobileNavOpen(true)} type="button">☰</button>
            <span className="breadcrumb">CampusPilot <span>/</span> {activeTitle}</span>
          </div>
          <div className="topbar-right">
            <span className="date-label">{new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date())}</span>
            <div className="user-chip">
              <span className="user-avatar">{user.name.trim().charAt(0).toUpperCase()}</span>
              <span className="user-chip-copy"><strong>{user.name}</strong><small>{roleLabel(user.role)}</small></span>
            </div>
            <button aria-label="Sign out" className="topbar-logout" onClick={logout} type="button">Sign out</button>
          </div>
        </header>

        <main className="page-content">
          {activeView === "overview" ? <OverviewPage onNavigate={navigate} token={token} user={user} /> : null}
          {activeView === "attendance" ? <AttendancePage notify={notify} token={token} user={user} /> : null}
          {activeView === "academic" && user.role === "student" ? <AcademicPage notify={notify} token={token} /> : null}
          {activeView === "materials" && user.role !== "student" ? <MaterialsPage notify={notify} token={token} /> : null}
          {activeView === "classroom" ? <ClassroomPage notify={notify} token={token} user={user} /> : null}
          {activeView === "coordinator" ? <CoordinatorPage notify={notify} token={token} user={user} /> : null}
          {activeView === "notifications" && user.role === "admin" ? <NotificationsPage notify={notify} token={token} /> : null}
        </main>
        <footer className="app-footer">
          <span>CampusPilot AI</span>
          <span>Collaborative campus management</span>
        </footer>
      </div>
      {notice ? <Toast kind={notice.kind} message={notice.message} onDismiss={() => setNotice(null)} /> : null}
    </div>
  );
}

function Toast({
  message,
  kind,
  onDismiss,
}: {
  message: string;
  kind: NoticeKind;
  onDismiss: () => void;
}) {
  return (
    <div className={`toast toast-${kind}`} role={kind === "error" ? "alert" : "status"}>
      <span className="toast-indicator" />
      <span>{message}</span>
      <button aria-label="Dismiss message" className="toast-dismiss" onClick={onDismiss} type="button">×</button>
    </div>
  );
}

export default App;
