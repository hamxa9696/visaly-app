import { Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";

const TIER_STYLE: Record<number, string> = {
  1: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  2: "bg-teal-50 text-teal-700 ring-teal-200",
  3: "bg-cyan-50 text-cyan-700 ring-cyan-200",
  4: "bg-blue-50 text-blue-700 ring-blue-200",
  5: "bg-slate-50 text-slate-500 ring-slate-200",
};
const TIER_SHORT: Record<number, string> = {
  1: "Programme + sponsor", 2: "Immigration programme", 3: "Offers sponsorship",
  4: "Licensed sponsor", 5: "No visa signal",
};

/** The visa route in words ("Atlantic Immigration Program (Nova Scotia)"), coloured by tier. */
export function RouteBadge({ tier, label }: { tier: number; label: string }) {
  return (
    <span title={label} className={`chip max-w-full ring-1 ring-inset ${TIER_STYLE[tier] ?? TIER_STYLE[5]}`}>
      <span className="size-1.5 shrink-0 rounded-full bg-current opacity-70" />
      <span className="truncate">{label}</span>
    </span>
  );
}

export function TierBadge({ tier, label }: { tier: number; label?: string }) {
  return (
    <span title={label} className={`chip ring-1 ring-inset ${TIER_STYLE[tier] ?? TIER_STYLE[5]}`}>
      <span className="size-1.5 rounded-full bg-current opacity-70" />
      {TIER_SHORT[tier] ?? "Unknown"}
    </span>
  );
}

const STATUS_STYLE: Record<string, string> = {
  qualified: "bg-sky-50 text-sky-700", docs_ready: "bg-teal-50 text-teal-700",
  parked: "bg-amber-50 text-amber-700", uncertain: "bg-amber-50 text-amber-700",
  submitted: "bg-emerald-50 text-emerald-700", acknowledged: "bg-emerald-50 text-emerald-700",
  assessment: "bg-indigo-50 text-indigo-700", interview: "bg-blue-50 text-blue-700",
  offer: "bg-emerald-100 text-emerald-800", rejected: "bg-slate-100 text-slate-500",
  withdrawn: "bg-slate-100 text-slate-500", dismissed: "bg-slate-100 text-slate-500",
};
const STATUS_LABEL: Record<string, string> = {
  qualified: "Needs documents", docs_ready: "Ready to apply", parked: "Needs you",
  uncertain: "Check email", submitted: "Applied", acknowledged: "Acknowledged",
  assessment: "Assessment", interview: "Interview", offer: "Offer", rejected: "Closed",
  withdrawn: "Withdrawn", dismissed: "Set aside",
};
export function StatusBadge({ status }: { status: string }) {
  return <span className={`chip ${STATUS_STYLE[status] ?? "bg-slate-100 text-slate-600"}`}>
    {STATUS_LABEL[status] ?? status}</span>;
}
export const statusLabel = (s: string) => STATUS_LABEL[s] ?? s;

/** The candidate's computer: words and shortcuts follow it (File Explorer and Ctrl on Windows). */
export const onWindows = () => /Win/i.test(navigator.platform || navigator.userAgent);
export const mailOpened = (opened?: string) => (opened === "drafts"
  ? "The email is in your mailbox's Drafts with your CV and cover letter attached. Drafts is open in your browser: read it and press Send."
  : opened === "compose"
    ? "Gmail is open with the email written. Drag in your CV and cover letter from the folder that opened, then press Send. To have them attached for you, store a Gmail app password on the Replies page."
  : opened === "file"
    ? "To have your CV and cover letter attached for you, store your mailbox's app password (see the Replies page). For now the email is open and the PDFs are selected in its folder."
    : "The email is open in Mail. Read it and press Send.");
export const folderApp = () => (onWindows() ? "File Explorer" : /Mac/i.test(navigator.platform) ? "Finder" : "its folder");
export const modKey = () => (/Mac/i.test(navigator.platform) ? "⌘" : "Ctrl ");

export function Spinner({ className = "size-4" }: { className?: string }) {
  return <Loader2 className={`${className} animate-spin text-teal`} />;
}

/** Abstract, organic shapes: the visual signature. */
export function Blobs({ className = "" }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 600 220" fill="none" aria-hidden preserveAspectRatio="xMidYMid slice">
      <defs>
        <linearGradient id="bl1" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#34d399" /><stop offset="1" stopColor="#14b8a6" />
        </linearGradient>
        <linearGradient id="bl2" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#22d3ee" /><stop offset="1" stopColor="#2563eb" />
        </linearGradient>
      </defs>
      <path d="M420 20c60-30 150 10 160 80s-60 120-130 110-120-40-120-95 30-70 90-95z" fill="url(#bl2)" opacity=".18" />
      <path d="M470 60c40-10 80 20 75 60s-50 60-85 45-35-30-30-60 10-38 40-45z" fill="url(#bl1)" opacity=".35" />
      <circle cx="380" cy="150" r="18" fill="#14b8a6" opacity=".35" />
      <circle cx="560" cy="30" r="8" fill="#2563eb" opacity=".45" />
      <path d="M300 200c40-50 110-60 160-30" stroke="url(#bl2)" strokeWidth="2" strokeLinecap="round" opacity=".5" />
      <path d="M330 210c40-36 90-44 130-22" stroke="url(#bl1)" strokeWidth="2" strokeLinecap="round" opacity=".4" />
    </svg>
  );
}

const FLAGS = new Set("ae at au be bg bh ca ch cy cz de dk ee es fi fr gb gr hr hu ie is it kw li lt lu lv mt nl no nz om pl pt qa ro sa se si sk us".split(" "));
const REGIONS = typeof Intl !== "undefined" && "DisplayNames" in Intl ? new Intl.DisplayNames(["en"], { type: "region" }) : null;

/** A country's name in English, from its two-letter code. */
export function countryName(code?: string | null) {
  const c = (code || "").toUpperCase();
  try { return (c.length === 2 && REGIONS?.of(c)) || c; } catch { return c; }
}

/** A country's flag (an image: Windows draws no flag emoji), its name on hover. With
 *  `named`, the flag stands for the name (screen readers read it); else the name is beside it.
 *  Flags: flag-icons (MIT), web/public/flags. Unknown countries get their code in a chip. */
export function flag(code?: string | null, named = false) {
  const c = (code || "").toLowerCase();
  const name = countryName(code);
  if (!FLAGS.has(c)) {
    return (
      <span title={name} className="inline-flex h-[15px] min-w-[22px] shrink-0 items-center justify-center rounded-[4px] border border-ink/15 bg-ink/[.04] px-1 align-middle font-mono text-[9.5px] font-semibold leading-none tracking-wide text-ink/70">
        {c.length === 2 ? c.toUpperCase() : "··"}
      </span>
    );
  }
  return (
    <img src={`/flags/${c}.svg`} alt={named ? name : ""} title={name} draggable={false} loading="lazy"
      className="inline-block h-[0.95em] w-[1.27em] shrink-0 rounded-[2px] object-cover align-[-0.12em] shadow-[0_0_0_1px_rgba(0,0,0,.1)]" />
  );
}

const LETTERS = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789·";
const DIGITS = " 0123456789";
/** Split-flap text: when the value changes, each cell turns through letters to the new one,
 *  left to right, like an airport departure board. Static under reduced motion. */
export function Flap({ text, width, tone = "", className = "" }: { text: string; width?: number; tone?: "" | "dim" | "go"; className?: string }) {
  const target = (width ? text.toUpperCase().slice(0, width).padEnd(width) : text.toUpperCase());
  const [shown, setShown] = useState(target);
  const [turning, setTurning] = useState<Set<number>>(new Set());
  const first = useRef(true);
  const FLAP_CHARS = /^[\d\s]*$/.test(target) ? DIGITS : LETTERS;
  useEffect(() => {
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (still) { setShown(target); return; }
    const from = first.current ? " ".repeat(target.length) : shown.padEnd(target.length);
    first.current = false;
    const steps = [...target].map((c, i) => {
      if (from[i] === c) return 0;
      const a = Math.max(0, FLAP_CHARS.indexOf(from[i] ?? " ")), b = FLAP_CHARS.indexOf(c);
      return b < 0 ? 1 : Math.min(((b - a + FLAP_CHARS.length) % FLAP_CHARS.length) || 1, 7) + Math.floor(i / 2);
    });
    let tick = 0;
    const max = Math.max(0, ...steps);
    if (!max) { setShown(target); return; }
    const id = setInterval(() => {
      tick++;
      const busy = new Set<number>();
      setShown([...target].map((c, i) => {
        if (tick >= steps[i]) return c;
        busy.add(i);
        return FLAP_CHARS[(FLAP_CHARS.indexOf(from[i] ?? " ") + tick + FLAP_CHARS.length) % FLAP_CHARS.length] || " ";
      }).join(""));
      setTurning(busy);
      if (tick >= max) { clearInterval(id); setTurning(new Set()); }
    }, 55);
    return () => clearInterval(id);
  }, [target]); // eslint-disable-line
  return (
    <span className={`whitespace-pre ${className}`} aria-label={text}>
      {[...shown].map((c, i) => <span key={i} aria-hidden className={`flap ${tone} ${turning.has(i) ? "turning" : ""}`}>{c}</span>)}
    </span>
  );
}

export function PageHeader({ title, sub, actions }: {
  title: ReactNode; sub?: ReactNode; actions?: ReactNode; art?: boolean;
}) {
  return (
    <header className="mb-7 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-[28px] font-semibold tracking-[-0.02em]">{title}</h1>
        {sub && <p className="mt-1 text-sm text-muted">{sub}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="card px-6 py-16 text-center">
      <h3 className="text-[17px] font-semibold">{title}</h3>
      {children && <p className="mx-auto mt-1.5 max-w-sm text-sm text-muted">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: ReactNode; accent?: boolean }) {
  return (
    <div className="card p-5">
      <div className="text-[13px] text-muted">{label}</div>
      <div className="mt-2 text-[30px] font-semibold leading-none tracking-[-0.02em] tabular-nums">{value}</div>
      {hint && <div className="mt-2 text-xs text-faint">{hint}</div>}
    </div>
  );
}

export type Notice = { title: string; lines: string[]; code?: string; link?: { href: string; label: string; same?: boolean } };
const NoticeCtx = createContext<(notice: Notice) => void>(() => {});
/** A message that stays on screen until the candidate closes it (a toast disappears). */
export const useNotice = () => useContext(NoticeCtx);
export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notice, setNotice] = useState<Notice | null>(null);
  const close = useCallback(() => setNotice(null), []);
  useEffect(() => {
    if (!notice) return;
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [notice, close]);
  return (
    <NoticeCtx.Provider value={setNotice}>
      {children}
      {notice && (
        <div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-deep/35 p-4 backdrop-blur-md" onClick={close}>
          <div role="alertdialog" aria-modal="true" aria-labelledby="notice-title" className="card my-auto w-full max-w-md !bg-white/95 p-7" onClick={(e) => e.stopPropagation()}>
            <h2 id="notice-title" className="text-xl font-semibold tracking-[-0.01em]">{notice.title}</h2>
            {notice.lines.map((line, i) => <p key={i} className="mt-2 text-sm text-muted">{line}</p>)}
            {notice.code && <code className="mt-3 block select-all break-all rounded-lg bg-black/[.05] px-3 py-2 text-xs">{notice.code}</code>}
            <div className="mt-6 flex flex-wrap justify-end gap-2">
              {notice.code && <button onClick={() => navigator.clipboard?.writeText(notice.code ?? "")} className="btn btn-ghost">Copy the line</button>}
              {notice.link && <a href={notice.link.href} {...(notice.link.same ? { onClick: close } : { target: "_blank", rel: "noopener noreferrer" })} className="btn btn-ghost">{notice.link.label}</a>}
              <button autoFocus onClick={close} className="btn btn-primary">OK</button>
            </div>
          </div>
        </div>
      )}
    </NoticeCtx.Provider>
  );
}

/** What to say after "Open the email": a notice when it went to the mailbox's Drafts, and
 * one that says how to have the PDFs attached when it opened without them. */
export type MailResult = { opened?: string; to?: string; subject?: string; attached?: number; store?: string | null; system?: string };
export const composeNotice = (_r: MailResult): Notice => ({
  title: "The email is written. Your CV and cover letter need adding.",
  lines: [
    "Gmail does not let any app add files through a link, so they are not attached yet. For this email, drag the two PDFs from the folder that opened into the Gmail window, then press Send.",
    "To have every email arrive in your Drafts with both PDFs already attached, connect your email once. It takes about 3 minutes, and Settings shows every step.",
  ],
  link: { href: "/settings#email", label: "Connect your email", same: true },
});
export const draftsNotice = (r: MailResult): Notice => ({
  title: "Your email is in Drafts. Please review it and send it.",
  lines: [
    `Visaly saved the email${r.to ? ` to ${r.to}` : ""}${r.attached ? `, with your CV and cover letter attached,` : ""} in your mailbox's Drafts folder. Nothing has been sent yet.`,
    `Drafts is open in your browser. Click the email${r.subject ? ` "${r.subject}"` : ""}, check it, and press Send.`,
    "Visaly sees it in your Sent folder within a minute and marks the application as sent. You don't need to do anything else.",
  ],
});

type Toast = { id: number; text: string; tone: "ok" | "error" };
const ToastCtx = createContext<(text: string, tone?: "ok" | "error") => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: "ok" | "error" = "ok") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text, tone }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 4200);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed bottom-5 left-1/2 z-50 flex -translate-x-1/2 flex-col items-center gap-2">
        {items.map((t) => (
          <div key={t.id} className={`fade-in pointer-events-auto rounded-xl px-4 py-2.5 text-sm font-medium shadow-lg ${
            t.tone === "error" ? "bg-rose-600 text-white" : "bg-deep text-white"}`}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
