import { ArrowRight, CalendarCheck, CircleX, Clock, MailCheck } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import type { Stats } from "../pages/Today";
import { Rise } from "./motion";
import { flag } from "./ui";

/** The charts on Today. One hue (teal) for amounts; status colours only for replies, each
 *  with an icon and a word, so nothing is told by colour alone. Every chart has a hover
 *  read-out and its numbers in text. */

const BAR = "#0d9488"; // teal-600: the one hue for amounts
const BAR_SOFT = "#99f6e4"; // teal-200: the part that is not yet the whole

function Panel({ title, note, to, link, children, className = "" }: {
  title: string; note?: string; to?: string; link?: string; children: ReactNode; className?: string;
}) {
  return (
    <Rise as="section" className={`card flex flex-col p-5 ${className}`}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold">{title}</h2>
          {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
        </div>
        {to && <Link to={to} className="flex shrink-0 items-center gap-1 text-xs font-semibold text-teal-700 hover:underline">{link}<ArrowRight className="size-3.5" /></Link>}
      </div>
      {children}
    </Rise>
  );
}

const dayName = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });

/** Applications sent per day, the last two weeks. */
export function SentChart({ stats }: { stats: Stats }) {
  const days = stats.days;
  const top = Math.max(4, ...days.map((d) => d.sent));
  const [hover, setHover] = useState<number | null>(null);
  const total = days.reduce((n, d) => n + d.sent, 0);
  const shown = hover === null ? null : days[hover];
  const W = 560, H = 160, gap = 6, bw = (W - gap * (days.length - 1)) / days.length;
  const ticks = [0, Math.round(top / 2), top];
  return (
    <Panel title="Applications sent" note={`${total} in the last 14 days, ${stats.applications.sent_today} today`} to="/applications" link="All applications" className="lg:col-span-2">
      <div>
        <div className="mb-2 h-5 text-right text-xs" aria-live="polite">
          {shown ? <><b className="text-sm">{shown.sent}</b> sent <span className="text-muted">on {dayName(shown.day)}</span></>
            : <span className="text-faint">Point at a day to see its number</span>}
        </div>
        <svg viewBox={`0 -10 ${W + 28} ${H + 34}`} className="w-full" role="img" aria-label={`Applications sent per day: ${days.map((d) => `${dayName(d.day)} ${d.sent}`).join(", ")}`}>
          {ticks.map((t) => {
            const y = H - (t / top) * H;
            return <g key={t}><line x1={28} x2={W + 28} y1={y} y2={y} stroke="#e2ebe8" strokeDasharray={t ? "3 4" : undefined} />
              <text x={22} y={y + 4} textAnchor="end" fontSize="10" fill="#8a9aa1">{t}</text></g>;
          })}
          {days.map((d, i) => {
            const h = d.sent ? Math.max(4, (d.sent / top) * H) : 0;
            const x = 28 + i * (bw + gap);
            const first = i === 0 || new Date(`${d.day}T12:00:00`).getDay() === 1;
            return (
              <g key={d.day} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                <rect x={x - gap / 2} y={0} width={bw + gap} height={H + 24} fill="transparent" />
                {hover === i && <rect x={x - 2} y={0} width={bw + 4} height={H} rx={6} fill="#f0fdfa" />}
                {h > 0 && <path d={`M${x},${H} v${-(h - 4)} q0,-4 4,-4 h${bw - 8} q4,0 4,4 v${h - 4} z`} fill={hover === null || hover === i ? BAR : BAR_SOFT} />}
                {first && <text x={x + bw / 2} y={H + 16} textAnchor="middle" fontSize="10" fill="#5b6c74">{dayName(d.day).replace(/^\w+ /, "")}</text>}
              </g>
            );
          })}
        </svg>
      </div>
    </Panel>
  );
}

/** From the jobs in your roles to interviews, with how many go on at each step. */
export function Pipeline({ stats }: { stats: Stats }) {
  const steps = [
    { label: "Jobs in your roles", value: stats.jobs.relevant, to: "/jobs" },
    { label: "With a visa route", value: stats.jobs.with_route, to: "/jobs" },
    { label: "CV and letter written", value: stats.written ?? 0, to: "/applications" },
    { label: "Sent", value: stats.applications.sent, to: "/applications" },
    { label: "Employer replied", value: stats.replies.total, to: "/replies" },
    { label: "Interview or offer", value: stats.replies.interview + stats.replies.offer, to: "/replies" },
  ];
  const top = Math.max(1, steps[0].value);
  return (
    <Panel title="Your pipeline" note="From the jobs found to interviews">
      <ol className="flex flex-col gap-2.5">
        {steps.map((s, i) => {
          const before = i ? steps[i - 1].value : 0;
          const rate = i && before ? Math.round((100 * s.value) / before) : null;
          return (
            <li key={s.label}>
              <Link to={s.to} className="group block rounded-lg" title={`${s.label}: ${s.value.toLocaleString()}`}>
                <div className="flex items-baseline justify-between gap-2 text-xs">
                  <span className="text-muted group-hover:text-ink">{s.label}</span>
                  <span><b className="text-sm font-semibold tabular-nums">{s.value.toLocaleString()}</b>
                    {rate !== null && <span className="ml-1.5 text-faint">{rate}%</span>}</span>
                </div>
                <div className="mt-1 h-2 overflow-hidden rounded-full bg-canvas">
                  <div className="h-2 rounded-full transition-[width] duration-700" style={{ width: `${Math.max(s.value ? 1.5 : 0, (100 * s.value) / top)}%`, background: BAR }} />
                </div>
              </Link>
            </li>
          );
        })}
      </ol>
      <p className="mt-3 text-[11px] text-faint">The % is how many of the step before went on to this one.</p>
    </Panel>
  );
}

/** Jobs per country: all of them, and the part with a visa route. */
export function Countries({ stats }: { stats: Stats }) {
  const rows = [...stats.jobs.countries].sort((a, b) => b.with_route - a.with_route || b.total - a.total).slice(0, 8);
  const top = Math.max(1, ...rows.map((r) => r.total));
  return (
    <Panel title="Jobs by country" note="All jobs in your roles, and those with a visa route" to="/jobs" link="See the jobs">
      <div className="mb-3 flex gap-4 text-[11px] text-muted">
        <span className="flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-sm" style={{ background: BAR }} />With a visa route</span>
        <span className="flex items-center gap-1.5"><i className="inline-block size-2.5 rounded-sm" style={{ background: BAR_SOFT }} />Other jobs</span>
      </div>
      <ul className="flex flex-col gap-2">
        {rows.map((r) => (
          <li key={r.country}>
            <Link to={`/jobs?country=${r.country}`} className="group grid grid-cols-[minmax(0,8.5rem)_1fr_auto] items-center gap-3 text-sm"
              title={`${r.name}: ${r.total} jobs, ${r.with_route} with a visa route, ${r.new} new today`}>
              <span className="flex min-w-0 items-center gap-2 truncate"><span aria-hidden>{flag(r.country)}</span><span className="truncate group-hover:text-teal-700">{r.name}</span></span>
              <span className="flex h-2.5 overflow-hidden rounded-full bg-canvas" aria-hidden>
                <span className="h-full" style={{ width: `${(100 * r.with_route) / top}%`, background: BAR }} />
                <span className="h-full border-l-2 border-white" style={{ width: `${(100 * (r.total - r.with_route)) / top}%`, background: BAR_SOFT }} />
              </span>
              <span className="w-20 text-right text-xs tabular-nums"><b className="text-sm">{r.with_route}</b><span className="text-faint"> / {r.total}</span></span>
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

/** What employers answered, and where the applications went. */
export function Replies({ stats }: { stats: Stats }) {
  const r = stats.replies;
  const kinds = [
    { label: "Interview or offer", value: r.interview + r.offer, icon: <CalendarCheck className="size-4" />, tone: "text-emerald-700 bg-emerald-50" },
    { label: "Received it", value: r.acknowledged, icon: <MailCheck className="size-4" />, tone: "text-sky-700 bg-sky-50" },
    { label: "Not this time", value: r.rejected, icon: <CircleX className="size-4" />, tone: "text-slate-600 bg-slate-100" },
    { label: "No answer yet", value: Math.max(0, stats.applications.sent - r.total - r.acknowledged), icon: <Clock className="size-4" />, tone: "text-slate-500 bg-canvas" },
  ];
  const where = stats.by_country ?? [];
  return (
    <Panel title="Replies" note={r.rate !== null ? `${r.rate}% of what you sent has an employer's answer` : "Employers usually answer in 1 to 3 weeks"} to="/replies" link="All replies">
      <div className="grid grid-cols-2 gap-2">
        {kinds.map((k) => (
          <div key={k.label} className="flex items-center gap-2.5 rounded-xl border border-line p-2.5">
            <span className={`grid size-8 shrink-0 place-items-center rounded-lg ${k.tone}`}>{k.icon}</span>
            <div className="min-w-0"><div className="text-lg font-semibold leading-none tabular-nums">{k.value}</div><div className="mt-1 truncate text-[11px] text-muted">{k.label}</div></div>
          </div>
        ))}
      </div>
      {where.length > 0 && (
        <>
          <h3 className="mb-2 mt-5 text-xs font-semibold text-muted">Where you applied</h3>
          <table className="w-full text-sm">
            <thead><tr className="text-left text-[11px] text-faint"><th className="pb-1 font-medium">Country</th><th className="pb-1 text-right font-medium">Sent</th><th className="pb-1 text-right font-medium">Replied</th><th className="pb-1 text-right font-medium">Interviews</th></tr></thead>
            <tbody>
              {where.slice(0, 6).map((c) => (
                <tr key={c.country} className="border-t border-line">
                  <td className="py-1.5"><span aria-hidden className="mr-2">{flag(c.country)}</span>{c.name}</td>
                  <td className="py-1.5 text-right tabular-nums font-semibold">{c.sent}</td>
                  <td className="py-1.5 text-right tabular-nums">{c.replied}</td>
                  <td className="py-1.5 text-right tabular-nums">{c.interview}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Panel>
  );
}
