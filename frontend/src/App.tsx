import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
/*These are tool from React Router
Browserrouter enables page navigaion
Routes connects a URL(a web address that tells you r browser where a specific 
resource lives on the internet and how to fetch it) to a React component.
Navigate redirects the user to another URL
*/

import Login from "./pages/Login/Login";
import Bootstrap from "./pages/Bootstrap/Bootstrap";
import Chat from "./pages/Chat/Chat";
import Register from "./pages/Register/Register";
import VerifyCode from "./pages/Register/VerifyCode";
import Device from "./pages/Onboarding/Device/Device";
import AuthSuccess from "./pages/Login/AuthSuccess";
import ForgotPassword from "./pages/Login/ForgotPassword";
import ResetPassword from "./pages/Login/ResetPassword";
import DeviceAdmin from "./pages/Admin/DeviceAdmin/DeviceAdmin";
import AdminHome from "./pages/Admin/AdminHome/AdminHome";
import AddDocument from "./pages/Admin/AddDocument/AddDocument";
import EvalPage from "./pages/Admin/Eval/EvalPage";
import SongLibrary from "./pages/Songs/SongLibrary";
import MyDevices from "./pages/MyDevices/MyDevices";
import ProtectedRoute from "./components/ProtectedRoute";
/**Login, chat,and SongLibrary are import the page components */

/** This creates the main app component
 * App is the top-level component of the frontend. 
 * it decides which page should be displayed.*/
export default function App() {

  return (
    <BrowserRouter>

      <Routes>{/* Routes contains all the available routes in the application */}
        {/* Default redirect */}
        
        <Route path="/" element={<Navigate to="/login" replace />} />

        {/* Auth */}
        <Route path="/login" element={<Login />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword />} />
        <Route path="/auth-success" element={<AuthSuccess />} />
        <Route path="/register" element={<Register />} />
        <Route path="/register/verify" element={<VerifyCode />} />

        {/* Routing hub after login */}
        <Route path="/bootstrap" element={<Bootstrap />} />

        {/* Pages that need a login: no valid token → /login */}
        <Route element={<ProtectedRoute />}>
          {/* Onboarding */}
          <Route path="/onboarding">
            <Route path="device" element={<Device />} />
          </Route>

          {/* Main feature */}
          <Route path="/chat" element={<Chat />} />
          <Route path="/songs" element={<SongLibrary />} />
          <Route path="/devices" element={<MyDevices />} />
        </Route>

        {/* Admin (dev only) */}
        {import.meta.env.DEV && (
          <>
            <Route path="/admin" element={<AdminHome />} />
            <Route path="/admin/device" element={<DeviceAdmin />} />
            <Route path="/admin/add-document/:deviceModelId" element={<AddDocument />} />
            <Route path="/admin/eval" element={<EvalPage />} />
          </>
        )}

        {/* 404 */}
        <Route path="*" element={<div style={{ padding: 24 }}>404</div>} />
      </Routes>
    </BrowserRouter>
  );
}