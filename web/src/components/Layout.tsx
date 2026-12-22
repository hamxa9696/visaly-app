import { useYourTurn } from "../pages/Run";
import {
  Activity, Compass, FolderOpen, Globe2, Map as MapIcon, Menu, MessageCircle, MessagesSquare, Send, Settings, Sun, UserRound,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useSearchParams } from "react-router-dom";
import { useApi, type Task } from "../api";
import { useQueue } from "../queue";
import { isLive, useRun } from "../run";
import Assistant from "./Assistant";
import { Spinner, modKey } from "./ui";
import { taskLabel } from "../pages/Today";
import { api } from "../api";
import type { SetupStatus } from "../pages/Setup";

/** Set-up was skipped: searching works, applying waits for the candidate's details. */
function SetupBanner() {
  const { data } = useApi<SetupStatus>("/setup", 30000);
  if (data && !data.skipped && data.done && data.knowledge && data.knowledge !== "confirmed") return (
    <div className="mb-6 flex flex-wrap items-center gap-3 rounded-2xl bg-amber-50 px-4 py-3 text-sm ring-1 ring-inset ring-amber-200/70">
      <p className="min-w-[220px] flex-1 text-ink/80">
        <b className="font-semibold">{data.knowledge === "missing" ? "Visaly has not organised your documents yet." : "What Visaly knows about you changed."}</b> CVs and letters wait until you check and confirm it.
      </p>
      <NavLink to="/documents" className="btn btn-primary h-9">{data.knowledge === "missing" ? "Organise my documents" : "Check and confirm"}</NavLink>
    </div>
  );
  if (!data?.skipped) return null;
  const finish = async () => { await api("/setup/resume", {}); window.location.reload(); };
  return (
    <div className="mb-6 flex flex-wrap items-center gap-3 rounded-2xl bg-amber-50 px-4 py-3 text-sm ring-1 ring-inset ring-amber-200/70">
      <p className="min-w-[220px] flex-1 text-ink/80">
        <b className="font-semibold">You can search and look at jobs.</b> To prepare and send applications, Visaly still needs {(data.missing ?? []).join("; ") || "a few set-up steps"}.
      </p>
      <button onClick={finish} className="btn btn-primary h-9">Finish set-up</button>
    </div>
  );
}

type UpdateStatus = { available: boolean; behind: number; can_update: boolean; why: string | null; updating: boolean };

/** A newer Visaly is ready: one button pulls it, installs it and starts Visaly again. */
function UpdateBanner() {
  const { data } = useApi<UpdateStatus>("/update", 30 * 60 * 1000);
  const [phase, setPhase] = useState<"idle" | "updating" | "failed">("idle");
  const [error, setError] = useState<string | null>(null);
  if (!data?.can_update && phase === "idle" && !data?.updating) return null;
  const update = async () => {
    setError(null);
    try { await api("/update", {}); } catch (e) { setError((e as Error).message); return; }
    setPhase("updating");
    // Visaly stops, installs and starts again: the page comes back once it answers again
    const started = Date.now();
    let gone = false;
    const look = async () => {
      try {
        const res = await fetch("/api/setup", { cache: "no-store" });
        if (res.ok && gone) { window.location.reload(); return; }
        if (!res.ok) gone = true;
      } catch { gone = true; }
      if (Date.now() - started > 10 * 60 * 1000) { setPhase("failed"); return; }
      setTimeout(look, 3000);
    };
    setTimeout(look, 3000);
  };
  const busy = phase === "updating" || !!data?.updating;
  return (
    <div className="mb-6 flex flex-wrap items-center gap-3 rounded-2xl bg-teal-50 px-4 py-3 text-sm ring-1 ring-inset ring-teal-200/70" role="status">
      <p className="min-w-[220px] flex-1 text-ink/80">
        {phase === "failed"
          ? <><b className="font-semibold">Visaly did not come back after updating.</b> Start it again with <code>visaly</code> (or the Visaly icon on your desktop).</>
          : busy
            ? <><b className="font-semibold">Updating Visaly…</b> It restarts by itself; this page comes back in a minute or two.</>
            : <><b className="font-semibold">A newer Visaly is ready.</b> Updating takes a minute or two and keeps everything you have done.</>}
        {error && <span className="mt-1 block text-rose-700">{error}</span>}
      </p>
      {!busy && phase !== "failed" && <button onClick={update} className="btn btn-primary h-9">Update now</button>}
      {busy && <Spinner />}
    </div>
  );
}

const NAV = [
  { to: "/", label: "Today", icon: Sun },
  { to: "/jobs", label: "Jobs", icon: Compass },
  { to: "/applications", label: "Sent", icon: Send },
  { to: "/replies", label: "Replies", icon: MessagesSquare },
];
const LOWER = [
  { to: "/activity", label: "Activity", icon: Activity },
  { to: "/strategy", label: "Strategy", icon: MapIcon },
  { to: "/visa", label: "Visa search", icon: Globe2 },
  { to: "/documents", label: "Documents", icon: FolderOpen },
  { to: "/profile", label: "Profile", icon: UserRound },
  { to: "/settings", label: "Settings", icon: Settings },
];

function Mark() {
  return (
    <svg viewBox="0 0 512 512" className="size-8" aria-hidden>
      <defs>
        <linearGradient id="mk" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#34d399" /><stop offset=".55" stopColor="#14b8a6" /><stop offset="1" stopColor="#3b82f6" />
        </linearGradient>
      </defs>
      <path d="M96 150c40-46 120-44 160 26s86 146 160 120c-10 86-96 146-186 128S60 330 70 248c4-38 10-70 26-98z" fill="url(#mk)" />
      <circle cx="368" cy="150" r="46" fill="#5eead4" />
      <path d="M168 196l72 128 112-208" fill="none" stroke="#fff" strokeWidth="38" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Item({ to, label, icon: Icon, badge, live }: { to: string; label: string; icon: typeof Sun; badge?: number; live?: boolean }) {
  return (
    <NavLink to={to} end={to === "/"} className={({ isActive }) =>
      `group relative flex items-center gap-3 rounded-xl px-3 py-2 text-[13.5px] font-medium transition ${
        isActive ? "bg-white/10 text-white" : "text-teal-100/70 hover:bg-white/5 hover:text-white"}`}>
      {({ isActive }) => (<>
        {isActive && <span className="absolute left-0 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-r-full bg-gradient-to-b from-emerald-300 to-sky-400" />}
        <Icon className="size-[18px]" strokeWidth={isActive ? 2.2 : 1.8} />
        <span>{label}</span>
        {badge ? <span className="ml-auto grid h-5 min-w-5 place-items-center rounded-full bg-amber-400 px-1.5 text-[11px] font-bold text-deep">{badge}</span>
          : live ? <span className="live-dot ml-auto" /> : null}
      </>)}
    </NavLink>
  );
}

export default function Layout() {
  const [params, setParams] = useSearchParams();
  const [chat, setChat] = useState(params.get("assistant") === "1");
  const [menu, setMenu] = useState(false);  // the panel opened over the page on a narrow window
  const location = useLocation();
  useEffect(() => setMenu(false), [location.pathname]);
  const { data: tasks } = useApi<Task[]>("/tasks", 3000);
  const running = (tasks ?? []).filter((t) => t.status === "running" || t.status === "queued");
  const { data: queue } = useQueue(4000);
  const needs = useYourTurn();
  const { data: runState } = useRun(5000);
  const { data: stats } = useApi<{ replies: { interview: number; offer: number } }>("/stats", 30000);
  const replies = (stats?.replies.interview ?? 0) + (stats?.replies.offer ?? 0);  // what to act on
  const sending = isLive(runState?.run) || !!(queue?.sending.length || queue?.writing.length);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setChat((c) => !c); }
      if (e.key === "Escape") { setChat(false); setMenu(false); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => { if (params.get("assistant")) { params.delete("assistant"); setParams(params, { replace: true }); } }, []); // eslint-disable-line

  return (
    <div className="flex h-full">
      {menu && <div className="fixed inset-0 z-40 bg-deep/40 backdrop-blur-[1px] sm:hidden" onClick={() => setMenu(false)} />}
      {/* Shown from 640 px: Windows display scaling (125 %, 150 %) makes a half-screen window
          narrower than 768 CSS px. 232 px from 768 px, as always; a drawer below 640 px. */}
      <aside className={`${menu ? "fixed inset-y-0 left-0 z-50 flex shadow-2xl" : "hidden"} w-[232px] shrink-0 flex-col overflow-hidden bg-deep px-3 pb-4 pt-5 text-white sm:relative sm:z-auto sm:flex sm:w-[200px] sm:shadow-none md:w-[232px]`}>
        {/* one soft light behind the mark: the brand's colours, nothing more */}
        <div className="pointer-events-none absolute -left-20 -top-24 size-56 rounded-full bg-emerald-400/15 blur-3xl" />

        <div className="relative mb-7 flex items-center gap-2.5 px-2">
          <Mark />
          <div>
            <div className="text-[17px] font-bold tracking-tight">Visaly</div>
            <div className="-mt-0.5 text-[11px] text-teal-100/60">Work abroad, applied well</div>
          </div>
        </div>
        <nav className="relative flex flex-col gap-0.5">{NAV.map((n) => <Item key={n.to} {...n} {...(n.to === "/jobs" ? { badge: needs, live: sending } : n.to === "/replies" ? { badge: replies } : {})} />)}</nav>

        <button onClick={() => { setMenu(false); setChat(true); }}
          className="relative mt-5 flex items-center gap-3 rounded-xl border border-white/10 bg-white/[.06] px-3 py-2.5 text-left text-[13px] text-teal-50 transition hover:bg-white/10">
          <MessageCircle className="size-[18px]" />
          <span className="flex-1">Ask Visaly</span>
          <kbd className="rounded-md bg-white/10 px-1.5 py-0.5 text-[10px] text-teal-100/70">{modKey()}K</kbd>
        </button>

        <div className="relative mt-auto flex flex-col gap-0.5">
          {running.length > 0 && (
            <NavLink to="/activity" className="mb-2 flex items-center gap-2.5 rounded-xl bg-white/[.07] px-3 py-2.5 text-xs text-teal-50">
              <Spinner className="size-3.5" />
              <span className="truncate">{running[0].progress || `${taskLabel(running[0])}: waiting its turn`}</span>
              {running.length > 1 && <span className="ml-auto text-teal-100/60">+{running.length - 1}</span>}
            </NavLink>
          )}
          {LOWER.map((n) => <Item key={n.to} {...n} />)}
        </div>
      </aside>

      <main className="scroll-thin relative flex-1 overflow-y-auto">
        {needs > 0 && !["/jobs", "/"].includes(location.pathname) && (
          <NavLink to="/jobs?tab=desk" className="glass-pill attention-pill fixed right-6 top-5 z-20 max-sm:bottom-24 max-sm:right-4 max-sm:top-auto flex items-center gap-2.5 py-2 pl-3 pr-4 text-[13px] font-medium">
            <span className="relative flex size-2"><span className="absolute inset-0 animate-ping rounded-full bg-amber-400" /><span className="relative size-2 rounded-full bg-amber-500" /></span>
            {needs === 1 ? `${queue?.needs_you[0]?.company || "An application"} needs you` : `${needs} applications need you`}
          </NavLink>
        )}
        <div key={location.pathname} className="fade-in mx-auto max-w-[1180px] px-5 pb-24 pt-8 md:px-10">
          <UpdateBanner />
          <SetupBanner />
          <Outlet />
        </div>
      </main>

      {/* mobile nav */}
      <nav className="fixed inset-x-0 bottom-0 z-30 flex justify-around border-t border-line bg-white/95 py-2 backdrop-blur sm:hidden">
        {NAV.slice(0, 4).map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) =>
            `flex flex-col items-center gap-0.5 px-2 text-[10px] font-semibold ${isActive ? "text-teal-700" : "text-faint"}`}>
            <Icon className="size-5" />{label}
          </NavLink>
        ))}
        <button onClick={() => setChat(true)} className="flex flex-col items-center gap-0.5 px-2 text-[10px] font-semibold text-faint">
          <MessageCircle className="size-5" />Ask
        </button>
        <button onClick={() => setMenu(true)} aria-label="All pages" aria-expanded={menu} className="flex flex-col items-center gap-0.5 px-2 text-[10px] font-semibold text-faint">
          <Menu className="size-5" />More
        </button>
      </nav>

      <Assistant open={chat} onClose={() => setChat(false)} />
    </div>
  );
}
