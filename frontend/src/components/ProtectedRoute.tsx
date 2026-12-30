// src/components/ProtectedRoute.tsx
// Pages inside <ProtectedRoute> need a login.
// No token, or the token has expired → go to the login page.
// (Before: anyone could open /chat or /songs by typing the URL, and the page
//  then showed errors because every API call failed with 401.)
import { Navigate, Outlet } from "react-router-dom";

// A JWT has 3 parts: header.payload.signature. The payload has "exp" (expiry time, in seconds).
// We only READ it here to skip a request we know will fail.
// The backend still checks the signature, so this is not a security check by itself.
export function isTokenValid(token: string | null): boolean {
  if (!token) return false;
  try {
    const payload = token.split(".")[1];
    const json = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/")));
    if (typeof json.exp !== "number") return true; // no expiry info: let the backend decide
    return json.exp * 1000 > Date.now();
  } catch {
    return false; // not a real JWT
  }
}

export default function ProtectedRoute() {
  const token = localStorage.getItem("access_token");
  if (!isTokenValid(token)) {
    localStorage.removeItem("access_token");
    return <Navigate to="/login" replace />;
  }
  // Outlet = show the page that matched inside this route
  return <Outlet />;
}
