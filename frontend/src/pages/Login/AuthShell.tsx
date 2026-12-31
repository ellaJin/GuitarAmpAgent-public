// frontend/src/pages/Login/AuthShell.tsx
// Same frame as the login page: video on the left, card on the right.
// Used by Forgot Password and Reset Password so they don't sit in the top-left corner.
import React from "react";
import "./Login.css";
import loginVideo from "../../assets/login-video.mp4";

export default function AuthShell({ children }: { children: React.ReactNode }) {
  return (
    <div className="login-shell">
      <div className="login-container">
        <div className="login-left">
          <video className="login-video" src={loginVideo} muted playsInline autoPlay loop preload="auto" />
        </div>
        <div className="login-right">
          <div className="login-card">{children}</div>
        </div>
      </div>
    </div>
  );
}
