import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ago } from "../api";

export type Journey = {
  ready: number; applied: number; replied: number; interview: number; offer: number; rejected: number;
  latest: { status: string; updated_at: string; title: string; company: string } | null;
};
export type Scene = "gate" | "searching" | "boarding" | "hold" | "takeoff" | "reply" | "rejected" | "offer";

const DAY = 86_400_000;
const since = (iso?: string) => (iso ? Date.now() - new Date(iso).getTime() : Infinity);

/** Which state the card shows, from real events only, most important first. */
export function sceneOf(j: Journey, needsYou: number, searching: boolean): Scene {
  const last = j.latest;
  if (j.offer) return "offer";
  if (last && ["acknowledged", "assessment", "interview"].includes(last.status) && since(last.updated_at) < 7 * DAY) return "reply";
  if (last?.status === "rejected" && since(last.updated_at) < 3 * DAY) return "rejected";
  if (last?.status === "submitted" && since(last.updated_at) < 2 * DAY) return "takeoff";
  if (needsYou) return "hold";
  if (j.ready) return "boarding";
  if (searching) return "searching";
  return "gate";
}

/** Each state is a light: three colours that drift behind the glass, a pace, and a status word. */
const LIGHT: Record<Scene, { a: string; b: string; c: string; pace: number; shimmer: number; status: string; dot: string }> = {
  gate: { a: "#0f766e", b: "#1e3a8a", c: "#0b3b4a", pace: 38, shimmer: 0, status: "At the gate", dot: "#94a3b8" },
  searching: { a: "#14b8a6", b: "#2563eb", c: "#0e7490", pace: 16, shimmer: 5, status: "Searching", dot: "#5eead4" },
  boarding: { a: "#059669", b: "#0284c7", c: "#0d9488", pace: 24, shimmer: 9, status: "Boarding", dot: "#6ee7b7" },
  hold: { a: "#f59e0b", b: "#0f766e", c: "#b45309", pace: 26, shimmer: 0, status: "On hold", dot: "#fbbf24" },
  takeoff: { a: "#3b82f6", b: "#22d3ee", c: "#6366f1", pace: 14, shimmer: 6, status: "Departed", dot: "#93c5fd" },
  reply: { a: "#d97706", b: "#0d9488", c: "#ea580c", pace: 18, shimmer: 5, status: "Arriving", dot: "#fcd34d" },
  rejected: { a: "#475569", b: "#334155", c: "#64748b", pace: 40, shimmer: 0, status: "Cancelled", dot: "#cbd5e1" },
  offer: { a: "#059669", b: "#65a30d", c: "#0d9488", pace: 12, shimmer: 3.5, status: "Landed", dot: "#86efac" },
};

const STAGES: { key: keyof Journey; label: string }[] = [
  { key: "ready", label: "Ready" }, { key: "applied", label: "Applied" }, { key: "replied", label: "Replied" },
  { key: "interview", label: "Interview" }, { key: "offer", label: "Offer" },
];

/** A thin rail: how far the applications have got, each stage lit once something reaches it. */
function Rail({ journey, found }: { journey: Journey; found: number }) {
  const stops = [{ label: "Found", n: found }, ...STAGES.map((s) => ({ label: s.label, n: journey[s.key] as number }))];
  const reached = stops.reduce((last, s, i) => (s.n > 0 ? i : last), 0);
  return (
    <div className="relative mt-8">
      <div className="absolute left-0 right-0 top-[5px] h-px bg-white/15" />
      <div className="rail-fill absolute left-0 top-[5px] h-px bg-gradient-to-r from-white/70 to-white" style={{ width: `${(reached / (stops.length - 1)) * 100}%` }} />
      <ol className="relative grid grid-cols-6">
        {stops.map((s, i) => (
          <li key={s.label} className={`flex flex-col ${i === 0 ? "items-start" : i === stops.length - 1 ? "items-end" : "items-center"}`}>
            <span className={`size-[11px] rounded-full border ${i <= reached ? "border-white bg-white" : "border-white/30 bg-transparent"} ${i === reached ? "rail-now" : ""}`} />
            <span className={`mt-2 text-[11px] ${i <= reached ? "text-white/85" : "text-white/40"}`}>{s.label}</span>
            <span className={`text-[15px] font-semibold tabular-nums ${i <= reached ? "text-white" : "text-white/35"}`}>{s.n}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export type Moment = {
  key: string; light: Scene; label: string; headline: ReactNode; sub: ReactNode;
  action?: { label: string; to: string }; live?: boolean;
};

const DWELL = 7000;

/** Today's opening card. It opens on where things stand, then takes turns announcing what is
 *  happening right now (sending, new jobs, something that needs you, a reply); the light behind
 *  the glass changes with each one. Hover holds the current one. */
export default function StatusCard({ moments, kicker, journey, found, children }: {
  moments: Moment[]; kicker?: ReactNode; journey: Journey; found: number; children?: ReactNode;
}) {
  const [index, setIndex] = useState(0);
  const [held, setHeld] = useState(false);
  const count = moments.length;
  useEffect(() => {
    if (held || count < 2) return;
    const timer = setTimeout(() => setIndex((i) => (i + 1) % count), DWELL);
    return () => clearTimeout(timer);
  }, [index, held, count]);
  const m = moments[index % Math.max(1, count)] ?? moments[0];
  const l = LIGHT[m.light];
  const vars = { "--la": l.a, "--lb": l.b, "--lc": l.c, "--pace": `${l.pace}s`, "--shimmer": `${l.shimmer || 9}s` } as CSSProperties;
  return (
    <section className="status-card relative mb-7 overflow-hidden rounded-[28px] bg-deep text-white" style={vars}
      data-scene={m.light} onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)}>
      <div className="light" aria-hidden><i /><i /><i /></div>
      {l.shimmer > 0 && <div key={`s${index}`} className="shimmer" aria-hidden />}
      <div className="relative px-7 pb-7 pt-6 md:px-10 md:pb-8 md:pt-8">
        <div className="mb-6 flex items-center justify-between gap-4">
          <span key={`p${index}`} className="moment-in inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-3 py-1 text-[12px] font-medium backdrop-blur-md">
            <span className="status-dot size-1.5 rounded-full" style={{ background: l.dot, color: l.dot }} />{m.label}
          </span>
          <div className="flex items-center gap-4">
            {kicker && <span className="hidden text-[13px] text-white/60 sm:inline">{kicker}</span>}
            {count > 1 && (
              <div className="flex gap-1.5" role="tablist" aria-label="What is happening">
                {moments.map((x, i) => (
                  <button key={x.key} role="tab" aria-selected={i === index} aria-label={String(x.label)} onClick={() => setIndex(i)}
                    className="relative h-1 w-6 overflow-hidden rounded-full bg-white/20">
                    {i < index && <span className="absolute inset-0 bg-white/70" />}
                    {i === index && <span key={`b${index}`} className={`moment-bar absolute inset-0 origin-left bg-white ${held ? "paused" : ""}`} style={{ animationDuration: `${DWELL}ms` }} />}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
        <div key={`t${index}`} className="moment-in min-h-[92px]">
          <h1 className="max-w-2xl text-[32px] font-semibold leading-[1.15] tracking-[-0.02em] md:text-[38px]">{m.headline}</h1>
          <p className="mt-2 flex max-w-xl flex-wrap items-center gap-x-3 gap-y-1 text-[15px] text-white/70">
            {m.live && <span className="live-dot" />}{m.sub}
            {m.action && <Link to={m.action.to} className="font-medium text-white underline decoration-white/30 underline-offset-4 hover:decoration-white">{m.action.label}</Link>}
          </p>
        </div>
        {children}
        <Rail journey={journey} found={found} />
      </div>
    </section>
  );
}

export function sceneWords(scene: Scene, j: Journey, ctx: { ready: number; needs: number; total: number; visa: number }) {
  const l = j.latest;
  const when = l ? ago(l.updated_at) : "";
  switch (scene) {
    case "offer": return { headline: "You have an offer", sub: "The next step is the visa. Open Applications for the details." };
    case "reply": return { headline: l?.status === "interview" || l?.status === "assessment" ? `Interview stage with ${l?.company}` : `${l?.company} replied`, sub: `${l?.title}, ${when}.` };
    case "rejected": return { headline: `${l?.company} said no`, sub: `${l?.title}. ${ctx.ready ? `${ctx.ready} more ${ctx.ready === 1 ? "application is" : "applications are"} ready to send.` : "There are plenty more jobs waiting."}` };
    case "takeoff": return { headline: `Applied to ${l?.company}`, sub: `${l?.title}, sent ${when}. Visaly is watching for a reply.` };
    case "hold": return { headline: `${ctx.needs} ${ctx.needs === 1 ? "application needs" : "applications need"} you`, sub: "A sign-in, a question or a quick check before they can go." };
    case "boarding": return { headline: `${ctx.ready} ${ctx.ready === 1 ? "application is" : "applications are"} ready to send`, sub: "CVs and cover letters are written. Review them, then send." };
    case "searching": return { headline: "Looking for new jobs", sub: `${ctx.total} found in your six countries so far, ${ctx.visa} with a visa route.` };
    default: return { headline: "All quiet", sub: `${ctx.total} jobs are waiting in your six countries, ${ctx.visa} with a visa route.` };
  }
}
