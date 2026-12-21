import { motion, useReducedMotion } from "motion/react";
import { type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { NumberTicker, Ripple } from "./magic";

/** Motion used across Visaly: one entrance per page, numbers that count, and loops only
 *  while something is really happening. All of it stands still under "reduce motion". */

const EASE = [0.22, 1, 0.36, 1] as const;

/** Numbers count up once, the first time the app opens; after that they simply show. */
let counted = false;
export function CountUp({ value, className = "" }: { value: number; className?: string }) {
  if (counted) return <span className={`inline-block tabular-nums ${className}`}>{value.toLocaleString()}</span>;
  setTimeout(() => { counted = true; }, 1500);
  return <NumberTicker value={value} className={className} />;
}

/** Children rise in one after another, once, when the page opens. */
export function Stagger({ children, className = "", gap = 0.06 }: { children: ReactNode; className?: string; gap?: number }) {
  return (
    <motion.div className={className} initial="hidden" animate="shown"
      variants={{ hidden: {}, shown: { transition: { staggerChildren: gap } } }}>
      {children}
    </motion.div>
  );
}
export function Rise({ children, className = "", as = "div" }: { children: ReactNode; className?: string; as?: "div" | "li" | "section" }) {
  const still = useReducedMotion();
  const Tag = motion[as] as typeof motion.div;
  return (
    <Tag className={className}
      variants={{ hidden: still ? { opacity: 0 } : { opacity: 0, y: 14, filter: "blur(4px)" },
        shown: { opacity: 1, y: 0, filter: "blur(0px)", transition: { duration: 0.5, ease: EASE } } }}>
      {children}
    </Tag>
  );
}

/** The last two weeks as bars that grow from the baseline. */
export function Bars({ days }: { days: { day: string; sent: number }[] }) {
  const still = useReducedMotion();
  const top = Math.max(1, ...days.map((d) => d.sent));
  const label = (iso: string) => new Date(iso + "T12:00:00").toLocaleDateString([], { weekday: "short", day: "numeric" });
  return (
    <div className="flex h-24 items-end gap-1.5" role="img" aria-label={`Applications sent in the last ${days.length} days: ${days.reduce((n, d) => n + d.sent, 0)}`}>
      {days.map((d, i) => (
        <div key={d.day} className="group relative flex h-full flex-1 items-end" title={`${label(d.day)}: ${d.sent} sent`}>
          <motion.div className={`w-full rounded-t-md ${d.sent ? "bg-gradient-to-t from-teal-500 to-emerald-300" : "bg-teal-900/[.07]"}`}
            initial={still ? false : { height: 3 }} animate={{ height: d.sent ? `${Math.max(12, (d.sent / top) * 100)}%` : 3 }}
            transition={{ duration: 0.7, delay: 0.25 + i * 0.03, ease: EASE }} />
        </div>
      ))}
    </div>
  );
}

/** Shown while a job search is running: rings breathing out from a search mark. */
export function Radar({ size = 56 }: { size?: number }) {
  return (
    <span className="relative grid shrink-0 place-items-center overflow-hidden rounded-2xl bg-teal-50" style={{ width: size, height: size }} role="img" aria-label="Searching">
      <Ripple mainCircleSize={size * 0.3} step={size * 0.24} numCircles={4} mainCircleOpacity={0.5} />
      <span className="relative size-2 rounded-full bg-teal-600" />
    </span>
  );
}

/** A paper plane flying its loop: shown while an application is on its way. */
export function Plane({ className = "" }: { className?: string }) {
  const still = useReducedMotion();
  return (
    <motion.svg viewBox="0 0 24 24" className={`size-4 ${className}`} fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden
      animate={still ? undefined : { x: [0, 3, 0], y: [0, -3, 0], rotate: [0, -6, 0] }}
      transition={{ duration: 1.6, repeat: Infinity, ease: "easeInOut" }}>
      <path d="M22 2 11 13" /><path d="M22 2 15 22l-4-9-9-4 20-7Z" />
    </motion.svg>
  );
}

export function JobSteps({ applying, badge }: { applying?: boolean; badge?: number }) {
  const steps = [
    { to: "/jobs", label: "Find jobs", n: 1, end: true },
    { to: "/jobs/apply", label: "Apply", n: 2, end: false },
  ];
  return (
    <nav aria-label="Steps" className="mb-6 inline-flex rounded-2xl bg-teal-900/[.06] p-1">
      {steps.map((s) => (
        <NavLink key={s.to} to={s.to} end={s.end} className="relative rounded-xl px-4 py-2 text-sm font-semibold">
          {({ isActive }) => (<>
            {isActive && <motion.span layoutId="job-step" className="absolute inset-0 rounded-xl bg-white shadow-soft"
              transition={{ type: "spring", stiffness: 420, damping: 34 }} />}
            <span className={`relative flex items-center gap-2 ${isActive ? "text-ink" : "text-muted"}`}>
              <span className={`grid size-5 place-items-center rounded-full text-[11px] ${isActive ? "bg-teal-600 text-white" : "bg-teal-900/10"}`}>{s.n}</span>
              {s.label}
              {s.n === 2 && applying && <span className="live-dot" />}
              {s.n === 2 && !!badge && <span className="grid h-5 min-w-5 place-items-center rounded-full bg-amber-400 px-1.5 text-[11px] font-bold text-deep">{badge}</span>}
            </span>
          </>)}
        </NavLink>
      ))}
    </nav>
  );
}
