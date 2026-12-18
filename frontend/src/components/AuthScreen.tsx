import { useState, type FormEvent } from "react";

import { api } from "../api/client";
import type { AuthResponse, User } from "../types/api";

interface AuthScreenProps {
  onAuthenticated: (session: { token: string; user: User }) => void;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}

export function AuthScreen({ onAuthenticated, notify }: AuthScreenProps) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    try {
      if (mode === "register") {
        const registered = await api.post<User>("/auth/register", {
          name: name.trim(),
          email: email.trim(),
          password,
        });
        notify(`Student account created (ID ${registered.id}). Sign in to continue.`, "success");
        setMode("login");
        setPassword("");
        return;
      }

      const result = await api.post<AuthResponse>("/auth/login", {
        email: email.trim(),
        password,
      });
      onAuthenticated({ token: result.access_token, user: result.user });
      notify(`Welcome back, ${result.user.name}.`, "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Unable to complete sign in.", "error");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-brand-panel">
        <div className="brand-lockup brand-lockup-light">
          <span className="brand-mark">C</span>
          <span>CampusPilot <strong>AI</strong></span>
        </div>
        <div className="auth-copy">
          <span className="eyebrow eyebrow-light">SMART CAMPUS • CONNECTED LEARNING</span>
          <h1>One campus.<br />A smarter way forward.</h1>
          <p>
            Bring attendance, academic support, multilingual learning and
            autonomous classroom workflows together in one place.
          </p>
          <div className="auth-feature-list">
            <div><span className="feature-check">01</span><span>Grounded academic assistance</span></div>
            <div><span className="feature-check">02</span><span>Connected classroom workflows</span></div>
            <div><span className="feature-check">03</span><span>Purpose-built campus agents</span></div>
          </div>
        </div>
        <div className="auth-footer-note">Built for better learning experiences.</div>
      </section>

      <section className="auth-form-panel">
        <div className="auth-form-wrap">
          <div className="mobile-brand brand-lockup">
            <span className="brand-mark">C</span>
            <span>CampusPilot <strong>AI</strong></span>
          </div>
          <span className="eyebrow">WELCOME TO CAMPUSPILOT</span>
          <h2>{mode === "login" ? "Sign in to your account" : "Create your student account"}</h2>
          <p className="muted auth-subtitle">
            {mode === "login"
              ? "Use your campus credentials to continue."
              : "Student self-registration is open. Staff accounts are provisioned by an administrator."}
          </p>

          <div className="auth-tabs" role="tablist" aria-label="Account action">
            <button
              className={mode === "login" ? "auth-tab active" : "auth-tab"}
              type="button"
              role="tab"
              aria-selected={mode === "login"}
              onClick={() => setMode("login")}
            >
              Sign in
            </button>
            <button
              className={mode === "register" ? "auth-tab active" : "auth-tab"}
              type="button"
              role="tab"
              aria-selected={mode === "register"}
              onClick={() => setMode("register")}
            >
              Create account
            </button>
          </div>

          <form className="form-stack" onSubmit={submit}>
            {mode === "register" && (
              <label className="field">
                <span>Full name</span>
                <input
                  autoComplete="name"
                  maxLength={120}
                  minLength={1}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="Your name"
                  required
                  value={name}
                />
              </label>
            )}
            <label className="field">
              <span>Campus email</span>
              <input
                autoComplete="email"
                maxLength={320}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="name@college.edu"
                required
                type="email"
                value={email}
              />
            </label>
            <label className="field">
              <span>Password</span>
              <input
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                maxLength={72}
                minLength={mode === "register" ? 8 : 1}
                onChange={(event) => setPassword(event.target.value)}
                placeholder={mode === "register" ? "At least 8 characters" : "Enter your password"}
                required
                type="password"
                value={password}
              />
            </label>
            <button className="button button-primary button-wide" disabled={loading} type="submit">
              {loading ? <span className="button-spinner" /> : null}
              {loading ? "Please wait…" : mode === "login" ? "Sign in securely" : "Create student account"}
            </button>
          </form>

          <div className="auth-security-note">
            <span className="security-dot" />
            Your account is protected by secure, role-based access.
          </div>
          <p className="auth-help muted">
            Need a Faculty or Admin account? Contact your campus administrator.
          </p>
        </div>
      </section>
    </main>
  );
}
