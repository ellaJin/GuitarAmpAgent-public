// frontend/src/pages/Login/ForgotPassword.tsx
// Before: the button only waited 1.5 s and showed "check your email" (fake, nothing was sent).
// Now: it calls the backend, which sends a real reset link (or prints it in the log in development).
import React, { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../lib/api";
import AuthShell from "./AuthShell";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const { data } = await api.post("/auth/forgot-password", { email });
      // The backend says the same thing whether the email exists or not
      setMessage(data?.message ?? "If an account with that email exists, we sent a reset link.");
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      setError(typeof detail === "string" ? detail : "Please enter a valid email address.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell>
      <header className="login-header">
        <h1 className="login-title">Reset Password</h1>
        <p className="login-subtitle">
          {message ?? "Enter your email to receive a password reset link."}
        </p>
      </header>

      {!message ? (
        <form onSubmit={handleSubmit}>
          <div className="login-field">
            <label htmlFor="reset-email" className="login-label">Email Address</label>
            <input
              id="reset-email"
              type="email"
              placeholder="name@example.com"
              className="login-input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>

          {error && (
            <div className="error-container" role="alert">
              <p className="error-text">{error}</p>
            </div>
          )}

          <button type="submit" className="main-btn" disabled={loading}>
            {loading ? "Sending..." : "Send Reset Link"}
          </button>
        </form>
      ) : (
        <Link to="/login" className="main-btn" style={{ display: "block", textAlign: "center", textDecoration: "none" }}>
          Back to Login
        </Link>
      )}

      <p className="signup-text">
        Remembered your password? <Link to="/login" className="signup-link">Log in</Link>
      </p>
    </AuthShell>
  );
}
