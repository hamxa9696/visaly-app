import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Link, Navigate, RouterProvider } from "react-router-dom";
import "./index.css";
import { polyfillCountryFlagEmojis } from "country-flag-emoji-polyfill";
import flagFont from "country-flag-emoji-polyfill/dist/TwemojiCountryFlags.woff2?url";

// Windows has no flag emoji: load the flag font bundled with Visaly (never from the internet)
polyfillCountryFlagEmojis("Twemoji Country Flags", flagFont);
if (/Windows/i.test(navigator.userAgent)) document.documentElement.classList.add("os-windows");
import Gate from "./components/Gate";
import Layout from "./components/Layout";
import { NoticeProvider, ToastProvider } from "./components/ui";
import Activity from "./pages/Activity";
import ApplicationDetail from "./pages/ApplicationDetail";
import DocumentEditor from "./pages/DocumentEditor";
import Applications from "./pages/Applications";
import Documents from "./pages/Documents";
import Jobs from "./pages/Jobs";
import Profile from "./pages/Profile";
import Replies from "./pages/Replies";
import Settings from "./pages/Settings";
import Strategy from "./pages/Strategy";
import Today from "./pages/Today";
import Visa from "./pages/Visa";

/** A page that does not exist, or a part of the app that failed: a way back, never a stack trace. */
function Lost({ broke }: { broke?: boolean }) {
  return (
    <div className="mx-auto max-w-md px-6 py-24 text-center">
      <h1 className="text-[22px] font-semibold tracking-[-0.01em]">{broke ? "This page didn't load" : "There's no page here"}</h1>
      <p className="mt-2 text-sm text-muted">{broke ? "Reload the page. If it happens again, restart Visaly; your applications and documents are kept." : "The address may be old or mistyped."}</p>
      <div className="mt-6 flex justify-center gap-2">
        {broke && <button onClick={() => window.location.reload()} className="btn btn-primary">Reload</button>}
        <Link to="/" className={`btn ${broke ? "btn-ghost" : "btn-primary"}`}>Go to Today</Link>
      </div>
    </div>
  );
}

const router = createBrowserRouter([
  {
    path: "/", element: <Gate><Layout /></Gate>, errorElement: <Lost broke />, children: [
      { index: true, element: <Today /> },
      { path: "jobs", element: <Jobs /> },
      { path: "needs", element: <Navigate to="/jobs?tab=desk" replace /> },
      { path: "applications", element: <Applications /> },
      { path: "sent", element: <Navigate to="/applications" replace /> },
      { path: "applications/:id", element: <ApplicationDetail /> },
      { path: "applications/:id/edit", element: <DocumentEditor /> },
      { path: "jobs/apply", element: <Navigate to="/jobs" replace /> },
      { path: "run", element: <Navigate to="/jobs" replace /> },
      { path: "queue", element: <Navigate to="/jobs" replace /> },
      { path: "replies", element: <Replies /> },
      { path: "browser", element: <Navigate to="/jobs?tab=desk" replace /> },
      { path: "activity", element: <Activity /> },
      { path: "documents", element: <Documents /> },
      { path: "profile", element: <Profile /> },
      { path: "strategy", element: <Strategy /> },
      { path: "visa", element: <Visa /> },
      { path: "settings", element: <Settings /> },
      { path: "*", element: <Lost /> },
    ],
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode><ToastProvider><NoticeProvider><RouterProvider router={router} /></NoticeProvider></ToastProvider></StrictMode>,
);

if ("serviceWorker" in navigator && import.meta.env.PROD) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js"));
}
