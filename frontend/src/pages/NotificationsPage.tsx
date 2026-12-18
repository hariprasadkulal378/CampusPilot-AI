import { useEffect, useState } from "react";

import { api } from "../api/client";
import {
  EmptyState,
  formatDate,
  PageHeader,
  Panel,
  StatusPill,
} from "../components/ui";
import type { DepartmentNotification } from "../types/api";

export function NotificationsPage({
  token,
  notify,
}: {
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  const [notifications, setNotifications] = useState<DepartmentNotification[]>([]);
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    try {
      const response = await api.get<{ notifications: DepartmentNotification[] }>(
        "/classroom/notifications",
        token,
      );
      setNotifications(response.notifications);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load notifications.", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // Load once per authenticated session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function markRead(id: number) {
    try {
      await api.put(`/classroom/notifications/${id}/read`, {}, token);
      setNotifications((current) => current.map((item) =>
        item.id === id ? { ...item, read_at: new Date().toISOString() } : item,
      ));
      notify("Notification marked as read.", "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not update notification.", "error");
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="ADMINISTRATION"
        title="Department notifications"
        description="In-app updates created when Faculty/Admin complete classroom sessions."
        action={<button className="button button-secondary" disabled={loading} onClick={() => void load()} type="button">Refresh notifications</button>}
      />
      <Panel title="Session completion updates" description="Notifications are scoped to your authenticated Admin account.">
        {loading ? <div className="skeleton-line" /> : null}
        {!loading && notifications.length === 0 ? (
          <EmptyState title="No notifications yet" description="Completed classroom sessions will appear here when an active Admin recipient is configured." />
        ) : null}
        <div className="notification-list">
          {notifications.map((item) => (
            <article className={item.read_at ? "notification-card is-read" : "notification-card"} key={item.id}>
              <span className="notification-marker">{item.read_at ? "✓" : "!"}</span>
              <div className="notification-main">
                <div className="notification-title-row">
                  <strong>{item.session_title}</strong>
                  <StatusPill status={item.read_at ? "completed" : "active"} />
                </div>
                <p>{item.subject} · {item.class_name} · Session #{item.session_id}</p>
                <small>Completed {formatDate(item.completed_at)}</small>
              </div>
              {!item.read_at ? (
                <button className="button button-secondary button-small" onClick={() => void markRead(item.id)} type="button">Mark read</button>
              ) : null}
            </article>
          ))}
        </div>
      </Panel>
      <Panel title="Staff account provisioning" className="spaced-panel">
        <div className="capability-note">
          <span className="capability-icon">i</span>
          <p>
            This backend does not expose a Faculty/Admin account-provisioning API.
            Public registration intentionally creates Students only, so staff
            provisioning is not offered here.
          </p>
        </div>
      </Panel>
    </>
  );
}
