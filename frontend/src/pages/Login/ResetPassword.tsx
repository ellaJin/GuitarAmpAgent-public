// frontend/src/pages/Login/ResetPassword.tsx
// The page the email link opens: /reset-password?token=...
// The user types a new password twice; the backend checks the token and saves it.
import React, { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../lib/api";
import AuthShell from "./AuthShell";

export default function ResetPassword() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password.length < 6) return setError("Password must be at least 6 characters.");
    if (password !== confirm) return setError("The two passwords don't match.");

    setLoading(true);
    try {
      await api.post("/auth/reset-password", { token, new_password: password });
      setDone(true);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setError(typeof detail === "string" ? detail : "This reset link is invalid or has expired.");
    } finally {
      setLoading(false);
    }
  };

  if (!token) {
    return (
      <AuthShell>
        <header className="login-header">
          <h1 className="login-title">Reset Password</h1>
          <p className="login-subtitle">This reset link is missing its token. Please ask for a new one.</p>
        </header>
        <Link to="/forgot-password" className="signup-link">Get a new reset link</Link>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <header className="login-header">
        <h1 className="login-title">Choose a new password</h1>
        <p className="login-subtitle">
          {done ? "Your password has been changed." : "Enter your new password twice."}
        </p>
      </header>

      {done ? (
        <Link to="/login" className="main-btn" style={{ display: "block", textAlign: "center", textDecoration: "none" }}>
          Log in
        </Link>
      ) : (
        <form onSubmit={handleSubmit}>
          <div className="login-field">
            <label htmlFor="new-password" className="login-label">New password</label>
            <input id="new-password" type="password" className="login-input"
              value={password} onChange={(e) => setPassword(e.target.value)} required />
          </div>
          <div className="login-field">
            <label htmlFor="confirm-password" className="login-label">Confirm new password</label>
            <input id="confirm-password" type="password" className="login-input"
              value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
          </div>

          {error && (
            <div className="error-container" role="alert">
              <p className="error-text">{error}</p>
              {error.includes("link") && (
                <Link to="/forgot-password" className="signup-link">Get a new reset link</Link>
              )}
            </div>
          )}

          <button type="submit" className="main-btn" disabled={loading}>
            {loading ? "Saving..." : "Save new password"}
          </button>
        </form>
      )}
    </AuthShell>
  );
}
