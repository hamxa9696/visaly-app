import {
  AlertTriangle, CheckCircle2, CircleHelp, ExternalLink, FileUp, Info, MinusCircle, Sparkles, Trophy, XCircle,
} from "lucide-react";
import { useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, useApi } from "../api";
import { plainError } from "./Activity";
import { Empty, PageHeader, Spinner, countryName, flag, useToast } from "../components/ui";

type Status = "met" | "not_met" | "unknown";
type Requirement = { id: string; text: string; status: Status; why: string; by: "documents" | "you" | "ai" | "rule"; needs: string[]; markable: boolean; obtainable: boolean };
type Factor = { id: string; label: string; points: number; max: number; why: string; state: "counted" | "unknown" | "not_counted"; needs: string[] };
type Verdict = "eligible" | "likely" | "needs_offer" | "possible" | "not_yet";
type Threshold = { country: string; amount?: number | null; currency?: string; per?: string; reduced?: number | null; source?: string; verified?: string; note?: string };
type Program = {
  id: string; name: string; kind: "points" | "requirements"; summary: string; source: string; last_checked: string;
  note?: string | null; verified?: "official" | "search" | "unconfirmed"; stale: boolean; overview?: boolean;
  thresholds?: Threshold[] | null; requirements: Requirement[]; counts: Record<Status, number>;
  has_ai: boolean; ai_at?: string | null; ai_stale?: boolean; needs_offer: boolean;
  verdict: Verdict; verdict_label: string; fit: number;
  points?: { total: number; pass: number; max: number; could: number; factors: Factor[] };
  ranking?: Ranking;
  fees?: Fees | null;
  documents?: Docs | null;
  country_name?: string;
  fee_help?: Help[];
};
type Step = { step: string; url?: string | null };
type Route = { known: boolean; how?: "apostille" | "legalisation" | "destination"; steps?: Step[]; source?: string; verified?: string; note?: string | null };
type Issue = { severity: "high" | "medium" | "low"; problem: string; fix: string };
type Review = { at: string; score: number; verdict: "ready" | "fix" | "wrong_document" | "unreadable"; summary: string; issues: Issue[]; strengths: string[] };
type Doc = {
  id: string; kind: string; name: string; must_show: string; required: true | string; who: "you" | "employer" | "authority";
  where: string; stage: "before" | "apply" | "appointment" | "arrival"; attest: string; translation?: string | null; note?: string | null;
  route?: Route; file?: string | null; review?: Review; review_stale?: boolean;
  group: "form" | "letter" | "document" | "employer"; form?: string | null; url?: string | null; online?: boolean | null;
  language?: string | null; length?: string | null;
};
type Docs = {
  items: Doc[]; submit?: { how: string; where: string; url?: string } | null; note?: string | null; about?: string | null; source?: string; checked?: string;
  verified?: string; origin?: string | null; origin_name?: string | null; ready: number; needed: number;
};
type Help = { kind: string; title: string; detail: string; who_qualifies?: string; source?: string; applies: "yes" | "no" | "ask" | "check" };
type Shown = { currency: string; amount: number | null; exact: boolean };
type Fee = { label: string; amount: number | null; currency: string; who: "you" | "employer"; per: string; main: boolean; note?: string; optional?: boolean; shown: Shown[] };
type Fees = {
  items: Fee[]; rates: Record<string, number>; source?: string; checked?: string; verified?: string; note?: string;
  home?: string | null; home_currency?: string | null; rates_as_of?: string; rates_source?: string;
};
type Draw = { date: string; number?: number; type: string; invitations?: number; cutoff: number; kind: string; open: boolean | null; above: boolean };
type Ranking = {
  factors: Factor[]; total: number; could: number; chance: "good" | "close" | "low"; say: string; draws: Draw[];
  categories: { key: string; label: string; who?: string | null; value?: boolean | null; ai?: boolean | null }[];
  source?: string; as_of?: string; lowest_open?: number | null;
};
type Country = { code: string; name: string; target: boolean; programs: Program[] };
type Option = { value: string; label: string };
type Question = {
  type: "date" | "choice" | "status" | "yes_no" | "number" | "ai" | "offers" | "count" | "scores" | "country"; label: string;
  unit?: string; max?: number; tests?: Option[]; link?: string; countries?: { code: string; name: string }[]; help?: string; options?: Option[];
  currency?: string; per?: "year" | "month"; document?: string; country?: string; program_id?: string; program?: string;
};
type Ask = Question & { id: string; affects: string[]; document_name?: string | null };
type Top = {
  id: string; name: string; country: string; country_name: string; verdict: Verdict; verdict_label: string; fit: number;
  points: { total: number; pass: number; could: number } | null; needs_offer: boolean; met: string[]; gaps: string[]; unknown: string[];
};
type Answers = {
  birth_date: string | null; languages: Record<string, string>; partner: "single" | "partner" | null;
  offers: Record<string, boolean>; marks: Record<string, boolean>; values: Record<string, any>; documents: Record<string, string>;
  visa_docs: Record<string, string>;
};
type View = {
  disclaimer: string; checked: string; has_profile: boolean; answers: Answers; countries: Country[];
  top: Top[]; asks: Ask[]; questions: Record<string, Question>;
  you: { age: number | null; age_from: string | null; education: string | null; education_line: string | null; years: number; roles: number; languages: Record<string, string>; partner: string | null };
};
type Ctx = {
  view: View; save: (change: Record<string, unknown>) => Promise<void>; check: (id: string) => void; busy: boolean; checking: string | null;
  review: (programme: string, doc: string, quiet?: boolean) => Promise<void>;
};

const RANK: Record<Verdict, number> = { eligible: 0, likely: 1, needs_offer: 2, possible: 3, not_yet: 4 };
const TONE: Record<Verdict, string> = {
  eligible: "bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-200",
  likely: "bg-teal-50 text-teal-700 ring-1 ring-inset ring-teal-200",
  needs_offer: "bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-200",
  possible: "bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-200",
  not_yet: "bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-200",
};
const DOT: Record<Verdict, string> = { eligible: "bg-emerald-500", likely: "bg-teal-500", needs_offer: "bg-sky-500", possible: "bg-amber-400", not_yet: "bg-rose-400" };
const ICON = {
  met: { icon: CheckCircle2, tone: "text-emerald-600", label: "Met" },
  not_met: { icon: XCircle, tone: "text-rose-600", label: "Not met" },
  unknown: { icon: CircleHelp, tone: "text-amber-600", label: "Unknown" },
};
const BY: Record<Requirement["by"], string> = { documents: "From your documents", you: "Your answer", ai: "AI reading of your facts", rule: "Set by the job offer" };
const CHECKED: Record<string, string> = {
  search: "Figures from search results of the official site: the page itself could not be read",
  unconfirmed: "Some figures are not confirmed on an official page",
};
const NAMES = typeof Intl !== "undefined" && "DisplayNames" in Intl ? new Intl.DisplayNames(["en"], { type: "language" }) : null;
const language = (code: string) => { try { return NAMES?.of(code) ?? code.toUpperCase(); } catch { return code.toUpperCase(); } };
const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
const money = (n: number, c: string) => `${n.toLocaleString()} ${c}`;

function best(c: Country) { return c.programs.reduce((a, p) => (RANK[p.verdict] < RANK[a] ? p.verdict : a), "not_yet" as Verdict); }

function readFile(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

function Pills({ options, value, onChange, busy }: { options: Option[]; value: unknown; onChange: (v: string | null) => void; busy: boolean }) {
  return (
    <span className="inline-flex flex-wrap gap-1">
      {options.map((o) => {
        const on = value === o.value;
        return (
          <button key={o.value} disabled={busy} onClick={() => onChange(on ? null : o.value)}
            className={`rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold ring-1 ring-inset transition ${on ? "bg-teal-600 text-white ring-teal-600" : "bg-white text-muted ring-line hover:text-ink"}`}>
            {o.label}
          </button>
        );
      })}
    </span>
  );
}
const YES_NO: Option[] = [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }];

/** Attach a document to an answer: it joins your documents (in a "Visa" folder) as well. */
function Attach({ qid, label, name, ctx }: { qid: string; label: string; name?: string | null; ctx: Ctx }) {
  const input = useRef<HTMLInputElement>(null);
  const [sending, setSending] = useState(false);
  const toast = useToast();
  const send = async (file: File) => {
    setSending(true);
    try {
      const added = await api<{ name: string }>("/documents", { name: file.name, data: await readFile(file), folder: "Visa" });
      await ctx.save({ documents: { [qid]: added.name || file.name } });
      toast("Added to your documents.");
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setSending(false); }
  };
  return (
    <span className="inline-flex items-center gap-2 text-xs text-muted">
      <input ref={input} type="file" hidden accept=".pdf,.docx,.txt,.md" onChange={(e) => e.target.files?.[0] && send(e.target.files[0])} />
      <button className="btn btn-ghost h-7 px-2.5 text-xs" disabled={sending || ctx.busy} onClick={() => input.current?.click()}>
        {sending ? <Spinner className="size-3" /> : <FileUp className="size-3.5" />}{name ? "Replace" : label}
      </button>
      {name && <span className="truncate" title={name}>{name}</span>}
    </span>
  );
}

/** One question, answered in its own form: a date, a choice, a status, yes/no, a figure, or a
 *  check by the AI; a document can be attached where one proves the answer. */
function Answer({ need, ctx, compact }: { need: string; ctx: Ctx; compact?: boolean }) {
  const { view, save, busy } = ctx;
  const a = view.answers;
  const [text, setText] = useState("");
  const [per, setPer] = useState<"year" | "month" | null>(null);
  if (need.startsWith("ai:")) {
    const id = need.slice(3);
    return (
      <button className="btn btn-ghost h-7 px-2.5 text-xs" disabled={busy || ctx.checking === id} onClick={() => ctx.check(id)}>
        {ctx.checking === id ? <Spinner className="size-3" /> : <Sparkles className="size-3.5" />}Check with AI
      </button>
    );
  }
  if (need.startsWith("mark:")) {
    const key = need.slice(5);
    const v = a.marks[key];
    return <span className="inline-flex items-center gap-2 text-xs text-muted">{!compact && "I meet this:"}
      <Pills busy={busy} options={YES_NO} value={v === undefined ? undefined : v ? "yes" : "no"}
        onChange={(x) => save({ marks: { [key]: x === null ? null : x === "yes" } })} /></span>;
  }
  const q = view.questions[need];
  if (!q) return null;
  const doc = q.document ? <Attach qid={need} label={q.document} name={a.documents[need]} ctx={ctx} /> : null;
  let control: ReactNode = null;
  if (need === "birth_date") {
    control = <BirthDate value={a.birth_date} busy={busy} save={(iso) => save({ birth_date: iso })} />;
  } else if (need === "partner") {
    control = <Pills busy={busy} options={q.options!} value={a.partner} onChange={(v) => save({ partner: v })} />;
  } else if (need.startsWith("lang:")) {
    control = <Pills busy={busy} options={q.options!} value={a.languages[need.slice(5)]} onChange={(v) => save({ languages: { [need.slice(5)]: v } })} />;
  } else if (need.startsWith("offer:")) {
    const v = a.offers[need.slice(6)];
    control = <Pills busy={busy} options={YES_NO} value={v === undefined ? undefined : v ? "yes" : "no"}
      onChange={(x) => save({ offers: { [need.slice(6)]: x === null ? null : x === "yes" } })} />;
  } else if (q.type === "number") {
    const saved = a.values[need] as { amount: number; per: string } | undefined;
    const unit = per ?? (saved?.per as "year" | "month") ?? q.per ?? "year";
    control = (
      <span className="inline-flex flex-wrap items-center gap-2">
        <input type="number" min={0} inputMode="decimal" className="input h-8 w-32" placeholder={saved ? String(saved.amount) : "Amount"}
          value={text} onChange={(e) => setText(e.target.value)} />
        <span className="text-xs text-muted">{q.currency} a</span>
        <select className="input h-8" value={unit} onChange={(e) => setPer(e.target.value as "year" | "month")}>
          <option value="year">year</option><option value="month">month</option>
        </select>
        <button className="btn btn-primary h-8 px-3 text-xs" disabled={busy || !text}
          onClick={async () => { await save({ values: { [need]: { amount: Number(text), per: unit } } }); setText(""); }}>Save</button>
        {saved && <span className="text-xs text-muted">Saved: {money(saved.amount, q.currency!)} a {saved.per}</span>}
      </span>
    );
  } else if (q.type === "count") {
    const saved = a.values[need] as number | undefined;
    control = (
      <span className="inline-flex flex-wrap items-center gap-2">
        <input type="number" min={0} max={q.max} step={1} className="input h-8 w-20" placeholder={saved != null ? String(saved) : "0"}
          value={text} onChange={(e) => setText(e.target.value)} />
        <span className="text-xs text-muted">{q.unit}</span>
        <button className="btn btn-primary h-8 px-3 text-xs" disabled={busy || text === ""}
          onClick={async () => { await save({ values: { [need]: Number(text) } }); setText(""); }}>Save</button>
        {saved != null && <span className="text-xs text-muted">Saved: {saved}</span>}
      </span>
    );
  } else if (q.type === "country") {
    control = (
      <select className="input h-8 w-56" value={(a.values[need] as string) ?? ""} disabled={busy}
        onChange={(e) => save({ values: { [need]: e.target.value || null } })}>
        <option value="">Choose a country</option>
        {(q.options ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    );
  } else if (q.type === "scores") {
    control = <Scores need={need} q={q} ctx={ctx} />;
  } else if (q.type === "yes_no") {
    control = <Pills busy={busy} options={YES_NO} value={a.values[need]} onChange={(v) => save({ values: { [need]: v } })} />;
  } else {
    control = <Pills busy={busy} options={q.options ?? []} value={a.values[need]} onChange={(v) => save({ values: { [need]: v } })} />;
  }
  const link = q.link ? <a className="text-xs text-teal-700 hover:underline" href={q.link} target="_blank" rel="noreferrer">See the official list</a> : null;
  return <span className="inline-flex flex-wrap items-center gap-2">{control}{doc}{link}</span>;
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** A date of birth typed as day, month (by name) and year: no calendar to scroll back decades. */
function BirthDate({ value, busy, save }: { value?: string | null; busy: boolean; save: (iso: string) => void }) {
  const [y0, m0, d0] = (value ?? "").split("-");
  const [day, setDay] = useState(d0 ? String(Number(d0)) : "");
  const [month, setMonth] = useState(m0 ? String(Number(m0)) : "");
  const [year, setYear] = useState(y0 ?? "");
  const d = Number(day), m = Number(month), y = Number(year);
  const now = new Date().getFullYear();
  const valid = /^\d{4}$/.test(year) && y >= now - 100 && y <= now - 14 && m >= 1 && m <= 12
    && Number.isInteger(d) && d >= 1 && d <= new Date(y, m, 0).getDate();
  const iso = valid ? `${year}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}` : "";
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <input aria-label="Day" inputMode="numeric" maxLength={2} placeholder="Day" className="input h-8 w-16"
        value={day} onChange={(e) => setDay(e.target.value.replace(/\D/g, ""))} />
      <select aria-label="Month" className="input h-8 w-36" value={month} onChange={(e) => setMonth(e.target.value)}>
        <option value="">Month</option>
        {MONTHS.map((name, i) => <option key={name} value={String(i + 1)}>{name}</option>)}
      </select>
      <input aria-label="Year" inputMode="numeric" maxLength={4} placeholder="Year" className="input h-8 w-20"
        value={year} onChange={(e) => setYear(e.target.value.replace(/\D/g, ""))} />
      <button className="btn btn-primary h-8 px-3 text-xs" disabled={busy || !valid || iso === value} onClick={() => save(iso)}>Save</button>
      {day && month && year.length === 4 && !valid && <span className="text-xs text-rose-700">Check the date.</span>}
    </span>
  );
}

const PARTS = ["listening", "reading", "writing", "speaking"] as const;

/** Four test scores and which test they are from. */
function Scores({ need, q, ctx }: { need: string; q: Question; ctx: Ctx }) {
  const saved = ctx.view.answers.values[need] as (Record<string, number> & { test: string }) | undefined;
  const [test, setTest] = useState(saved?.test ?? q.tests?.[0]?.value ?? "");
  const [parts, setParts] = useState<Record<string, string>>(() =>
    Object.fromEntries(PARTS.map((k) => [k, saved?.[k] != null ? String(saved[k]) : ""])));
  const ready = PARTS.every((k) => parts[k] !== "" && !Number.isNaN(Number(parts[k])));
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <select className="input h-8" value={test} onChange={(e) => setTest(e.target.value)}>
        {(q.tests ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      {PARTS.map((k) => (
        <label key={k} className="inline-flex items-center gap-1 text-xs text-muted">{k[0].toUpperCase() + k.slice(1)}
          <input type="number" min={0} step="any" className="input h-8 w-16" value={parts[k]}
            onChange={(e) => setParts({ ...parts, [k]: e.target.value })} /></label>
      ))}
      <button className="btn btn-primary h-8 px-3 text-xs" disabled={ctx.busy || !ready}
        onClick={() => ctx.save({ values: { [need]: { test, ...Object.fromEntries(PARTS.map((k) => [k, Number(parts[k])])) } } })}>Save</button>
    </span>
  );
}

function Disclaimer({ view }: { view: View }) {
  return (
    <div role="note" className="mb-6 flex gap-3 rounded-2xl bg-amber-50 px-4 py-3 text-[13px] text-ink/80 ring-1 ring-inset ring-amber-200/70">
      <Info className="mt-0.5 size-4 shrink-0 text-amber-600" />
      <p><b className="font-semibold">Guidance, not legal advice.</b> {view.disclaimer.replace(/^Guidance only, not legal advice\. /, "")} Rules last checked {day(view.checked)}.</p>
    </div>
  );
}

function TopRoutes({ view, open }: { view: View; open: (country: string, id: string) => void }) {
  if (!view.top.length) return null;
  return (
    <section className="card p-5">
      <h2 className="flex items-center gap-2 text-[15px] font-semibold"><Trophy className="size-4 text-amber-500" />Your top 3 routes</h2>
      <p className="mt-0.5 text-[13px] text-muted">Ranked from what Visaly knows now: what you already meet counts most, then how little is unknown, then whether a job offer is needed first.</p>
      <ol className="mt-4 grid gap-3 lg:grid-cols-3">
        {view.top.map((t, n) => (
          <li key={t.id} className="flex flex-col rounded-2xl bg-canvas p-4 ring-1 ring-inset ring-line">
            <div className="flex items-start gap-2">
              <span className="grid size-6 shrink-0 place-items-center rounded-full bg-deep text-[11px] font-bold text-white">{n + 1}</span>
              <div className="min-w-0 flex-1">
                <div className="text-[14px] font-semibold leading-snug">{t.name}</div>
                <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted">{flag(t.country)} {t.country_name}</div>
              </div>
            </div>
            <div className="mt-3 flex items-center gap-2">
              <span className={`chip ${TONE[t.verdict]}`}>{t.verdict_label}</span>
              {t.points && <span className="text-xs tabular-nums text-muted">{t.points.total} of {t.points.pass} points</span>}
            </div>
            <div className="mt-3 flex items-center gap-2 text-xs text-muted" title="How well the route fits now, out of 100">
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line"><div className="h-full bg-teal-600" style={{ width: `${t.fit}%` }} /></div>
              <span className="tabular-nums">{t.fit}</span>
            </div>
            <ul className="mt-3 space-y-1 text-xs">
              {t.met.slice(0, 2).map((m) => <li key={m} className="flex gap-1.5"><CheckCircle2 className="mt-px size-3.5 shrink-0 text-emerald-600" /><span className="line-clamp-2">{m}</span></li>)}
              {t.gaps.slice(0, 2).map((m) => <li key={m} className="flex gap-1.5"><XCircle className="mt-px size-3.5 shrink-0 text-rose-600" /><span className="line-clamp-2">{m}</span></li>)}
              {t.unknown.slice(0, 2).map((m) => <li key={m} className="flex gap-1.5"><CircleHelp className="mt-px size-3.5 shrink-0 text-amber-600" /><span className="line-clamp-2">{m}</span></li>)}
            </ul>
            <button className="btn btn-ghost mt-auto h-8 self-start text-xs" style={{ marginTop: 12 }} onClick={() => open(t.country, t.id)}>See the details</button>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Where the candidate has a job offer: tick the countries, or say there is none yet. */
function Offers({ q, ctx }: { q: Ask; ctx: Ctx }) {
  const offers = ctx.view.answers.offers;
  const none = () => ctx.save({ offers: Object.fromEntries((q.countries ?? []).map((c) => [c.code, false])) });
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {(q.countries ?? []).map((c) => {
        const on = offers[c.code] === true;
        return (
          <button key={c.code} disabled={ctx.busy} onClick={() => ctx.save({ offers: { [c.code]: on ? null : true } })}
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11.5px] font-semibold ring-1 ring-inset transition ${on ? "bg-teal-600 text-white ring-teal-600" : "bg-white text-muted ring-line hover:text-ink"}`}>
            {flag(c.code)}{c.name}
          </button>
        );
      })}
      <button className="btn btn-ghost h-7 px-2.5 text-xs" disabled={ctx.busy} onClick={none}>No offer yet</button>
    </span>
  );
}

function Needs({ ctx }: { ctx: Ctx }) {
  const asks = ctx.view.asks;
  if (!asks.length) return null;
  return (
    <section className="card p-5">
      <h2 className="text-[15px] font-semibold">What Visaly needs from you</h2>
      <p className="mt-0.5 text-[13px] text-muted">Each answer settles something still unknown; the ones that matter most for your best routes come first. Everything you give here is kept with the rest of your details.</p>
      <ul className="mt-3 divide-y divide-line/70">
        {asks.map((q) => (
          <li key={q.id} className="flex flex-col gap-2 py-3">
            <div className="min-w-0 text-[13px]">
              <div className="font-medium">{q.label}</div>
              <div className="text-xs text-muted">
                {q.help ? `${q.help} ` : ""}{q.type === "yes_no" && q.program ? `${q.program}. ` : ""}Helps: {q.affects.join(", ")}
              </div>
            </div>
            {q.type === "offers" ? <Offers q={q} ctx={ctx} /> : <Answer need={q.id} ctx={ctx} compact />}
          </li>
        ))}
      </ul>
    </section>
  );
}

function About({ ctx }: { ctx: Ctx }) {
  const { you } = ctx.view;
  return (
    <section className="card p-5">
      <h2 className="text-[15px] font-semibold">What the scores are worked out from</h2>
      <p className="mt-0.5 text-[13px] text-muted">Read from your confirmed profile and documents, and from your answers on this page.</p>
      <dl className="mt-4 grid gap-3 text-[13px] sm:grid-cols-2 lg:grid-cols-4">
        <div><dt className="label">Age</dt><dd className="mt-0.5">{you.age != null ? `${you.age} (${you.age_from})` : <span className="text-faint">Not given yet</span>}</dd></div>
        <div><dt className="label">Education</dt><dd className="mt-0.5" title={you.education_line ?? ""}>{you.education ? <>{you.education}<div className="truncate text-xs text-muted">{you.education_line}</div></> : <span className="text-faint">None found</span>}</dd></div>
        <div><dt className="label">Work experience</dt><dd className="mt-0.5">{you.roles ? `About ${you.years} years, ${you.roles} role${you.roles === 1 ? "" : "s"}` : <span className="text-faint">No dated roles</span>}</dd></div>
        <div><dt className="label">Languages</dt><dd className="mt-0.5">{Object.entries(you.languages).map(([k, v]) => `${language(k)} ${v}`).join(", ") || <span className="text-faint">None recorded</span>}</dd></div>
      </dl>
      <div className="mt-4 grid gap-3 border-t border-line pt-4 text-[13px] md:grid-cols-2">
        <div className="flex flex-wrap items-center gap-2"><span className="label w-24">English</span><Answer need="lang:en" ctx={ctx} compact /></div>
        <div className="flex flex-wrap items-center gap-2"><span className="label w-24">German</span><Answer need="lang:de" ctx={ctx} compact /></div>
        <div className="flex flex-wrap items-center gap-2"><span className="label w-24">Moving</span><Answer need="partner" ctx={ctx} compact /></div>
        <div className="flex flex-wrap items-center gap-2"><span className="label w-24">Date of birth</span><Answer need="birth_date" ctx={ctx} compact /></div>
      </div>
      <p className="mt-2 text-xs text-faint">Language levels are a guide: each programme accepts only its own tests (IELTS, CELPIP, Goethe and others).</p>
    </section>
  );
}

function Points({ p, ctx }: { p: Program; ctx: Ctx }) {
  const pts = p.points!;
  return (
    <div className="mt-4 rounded-2xl bg-canvas p-4 ring-1 ring-inset ring-line">
      <h4 className="text-[13px] font-semibold">How your points add up</h4>
      <table className="mt-2 w-full text-[13px]">
        <tbody>
          {pts.factors.map((f) => (
            <tr key={f.id} className="border-t border-line/70 align-top first:border-0">
              <td className="py-2 pr-3">
                <div className="font-medium">{f.label}</div>
                <div className="text-xs text-muted">{f.why}</div>
                {f.needs.length > 0 && (f.state === "unknown" || f.needs[0].startsWith("mark:")) && <div className="mt-1.5"><Answer need={f.needs[0]} ctx={ctx} compact /></div>}
              </td>
              <td className="whitespace-nowrap py-2 text-right tabular-nums">
                {f.state === "not_counted" ? <span className="text-xs text-faint">not counted</span>
                  : f.state === "unknown" ? <span className="text-amber-700">? <span className="text-faint">/ {f.max}</span></span>
                    : <>{f.points} <span className="text-faint">/ {f.max}</span></>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const CHANCE: Record<Ranking["chance"], string> = {
  good: "bg-emerald-50 text-emerald-800 ring-emerald-200", close: "bg-amber-50 text-amber-800 ring-amber-200",
  low: "bg-rose-50 text-rose-800 ring-rose-200",
};
const CHANCE_LABEL: Record<Ranking["chance"], string> = { good: "Within recent cut-offs", close: "Close to recent cut-offs", low: "Below recent cut-offs" };

/** Canada's Comprehensive Ranking System: the score that decides invitations, against recent rounds. */
function CRS({ r, ctx }: { r: Ranking; ctx: Ctx }) {
  const asked = new Set<string>();
  return (
    <div className="mt-4 rounded-2xl bg-canvas p-4 ring-1 ring-inset ring-line">
      <div className="text-[13px] font-semibold">Your ranking score (CRS)</div>
      <p className="text-xs text-muted">The 67 points only let you into the pool. Invitations go to the highest CRS scores in each round.</p>
      <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-[26px] font-semibold leading-none tabular-nums">{r.total}</span>
        <span className="text-sm text-muted">of 1,200</span>
        {r.could > r.total && <span className="text-xs text-faint">up to {r.could} once the unknowns are known</span>}
        <span className={`chip ring-1 ring-inset ${CHANCE[r.chance]}`}>{CHANCE_LABEL[r.chance]}</span>
      </div>
      <p className="mt-2 text-[13px]">{r.say}</p>
      <table className="mt-3 w-full text-[13px]">
        <tbody>
          {r.factors.map((f) => {
            const need = f.needs.find((n) => !asked.has(n) && (n.startsWith("mark:") || ctx.view.questions[n]));
            if (need) asked.add(need);
            return (
              <tr key={f.id} className="border-t border-line/70 align-top first:border-0">
                <td className="py-2 pr-3">
                  <div className="font-medium">{f.label}</div>
                  <div className="text-xs text-muted">{f.why}</div>
                  {need && <div className="mt-1.5"><Answer need={need} ctx={ctx} compact /></div>}
                </td>
                <td className="whitespace-nowrap py-2 text-right tabular-nums">
                  {f.state === "unknown" ? <span className="text-amber-700">{f.points || "?"} <span className="text-faint">/ {f.max}</span></span>
                    : <>{f.points} <span className="text-faint">/ {f.max}</span></>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {r.categories.length > 0 && (
        <div className="mt-3 border-t border-line/70 pt-3">
          <div className="text-xs font-semibold text-muted">Category rounds: do you qualify?</div>
          <ul className="mt-1.5 space-y-2">
            {r.categories.map((c) => (
              <li key={c.key} className="text-[13px]">
                <div className="font-medium">{c.label}</div>
                {c.who && <div className="text-xs text-muted">{c.who}</div>}
                {c.ai != null && c.value == null && <div className="text-xs text-teal-700">AI check: {c.ai ? "your work is in this category" : "your work is not in this category"}</div>}
                <div className="mt-1"><Answer need={`mark:${c.key}`} ctx={ctx} compact /></div>
              </li>
            ))}
          </ul>
        </div>
      )}
      {r.draws.length > 0 && (
        <div className="mt-3 border-t border-line/70 pt-3">
          <div className="text-xs font-semibold text-muted">Recent rounds (last 6 months)</div>
          <table className="mt-1.5 w-full text-xs">
            <thead><tr className="text-left text-faint"><th className="py-1 font-medium">Date</th><th className="font-medium">Round</th><th className="text-right font-medium">Cut-off</th><th className="text-right font-medium">Open to you</th></tr></thead>
            <tbody>
              {r.draws.map((d, i) => (
                <tr key={`${d.date}-${i}`} className="border-t border-line/60">
                  <td className="py-1 pr-2 whitespace-nowrap">{day(d.date)}</td>
                  <td className="pr-2">{d.type}</td>
                  <td className={`text-right tabular-nums ${d.above ? "text-emerald-700" : ""}`}>{d.cutoff}</td>
                  <td className="text-right">{d.open === true ? "Yes" : d.open === false ? "No" : "?"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {r.source && <a className="mt-1.5 inline-block text-xs text-teal-700 hover:underline" href={r.source} target="_blank" rel="noreferrer">All rounds on canada.ca{r.as_of ? ` (as of ${day(r.as_of)})` : ""}</a>}
        </div>
      )}
    </div>
  );
}

const PER: Record<string, string> = { applicant: "", partner: "for your partner", child: "for each child", year: "a year", person: "a person", application: "" };
const fmt = (s: Shown) => s.amount == null ? "—"
  : new Intl.NumberFormat(undefined, { style: "currency", currency: s.currency, maximumFractionDigits: s.amount >= 100 || !s.exact ? 0 : 2 }).format(s.amount);

const PARTNER_PER = new Set(["partner", "family member", "person"]);

/** How many times a fee is paid, for who is applying and for how many years. */
function times(x: Fee, people: number, years: number) {
  if (x.optional || x.amount == null) return 0;
  if (x.per === "year") return years * (x.who === "you" ? people : 1);
  if (x.per === "month") return years * 12;
  if (PARTNER_PER.has(x.per)) return people > 1 && x.who === "you" ? people - 1 : 0;
  return 1;
}

/** The fees as a total you pay up front, for you alone or with your partner and for the
 *  length of the visa, in the country's currency, your home currency and US dollars; then
 *  every charge, who pays it, and the notes. */
function FeeBox({ f, ctx }: { f: Fees; ctx: Ctx }) {
  const hasYears = f.items.some((x) => x.per === "year" || x.per === "month");
  const hasPartner = f.items.some((x) => PARTNER_PER.has(x.per) && x.who === "you");
  const [people, setPeople] = useState(ctx.view.answers.partner === "partner" && hasPartner ? 2 : 1);
  const [years, setYears] = useState(3);
  const main = f.items.find((x) => x.main);
  const local = main?.currency ?? f.items[0]?.currency;
  const currencies = [...new Set([local, f.home_currency, "USD"].filter(Boolean))] as string[];
  const rate = (c: string) => f.rates[c];
  const sum = (who: Fee["who"], to: string) => f.items.reduce((total, x) => {
    if (x.who !== who) return total;
    const n = times(x, people, years);
    if (!n || !rate(x.currency) || !rate(to)) return total;
    return total + (x.amount! / rate(x.currency)) * rate(to) * n;
  }, 0);
  const money = (amount: number, c: string, approx: boolean) => (approx ? "≈ " : "") + fmt({ currency: c, amount, exact: !approx });
  const yours = currencies.map((c) => ({ c, v: sum("you", c) }));
  const theirs = local ? sum("employer", local) : 0;
  const missing = f.items.filter((x) => x.amount == null);
  const optional = f.items.filter((x) => x.optional);
  const counted = f.items.filter((x) => x.who === "you" && times(x, people, years) > 0);
  const Seg = <T,>({ value, set, options }: { value: T; set: (v: T) => void; options: [T, string][] }) => (
    <span className="inline-flex overflow-hidden rounded-lg ring-1 ring-inset ring-line">
      {options.map(([v, label]) => (
        <button key={String(v)} onClick={() => set(v)}
          className={`px-2.5 py-1 text-xs font-medium transition ${v === value ? "bg-ink text-white" : "bg-white text-muted hover:text-ink"}`}>{label}</button>
      ))}
    </span>
  );
  return (
    <div className="mt-4 rounded-2xl bg-canvas p-4 ring-1 ring-inset ring-line">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[13px] font-semibold">What you pay up front</span>
        {f.verified && f.verified !== "official" && <span className="chip bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-200">{f.verified === "search" ? "Via search of the official site" : f.verified === "secondary" ? "From a secondary source" : "Not confirmed"}</span>}
      </div>
      {(hasPartner || hasYears) && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
          {hasPartner && <><span>Applying</span><Seg value={people} set={setPeople} options={[[1, "On my own"], [2, "With my partner"]]} /></>}
          {hasYears && <><span>for</span><Seg value={years} set={setYears} options={[[1, "1 year"], [2, "2 years"], [3, "3 years"], [5, "5 years"]]} /></>}
        </div>
      )}
      <div className="mt-3 grid gap-2 xl:grid-cols-3">
        {yours.map(({ c, v }, i) => (
          <div key={c} className="flex items-baseline justify-between gap-3 rounded-xl bg-white px-3 py-2.5 ring-1 ring-inset ring-line xl:block">
            <div className="text-[11px] text-muted">{i === 0 ? `You pay, ${c}` : c === "USD" ? "In US dollars" : `In your currency, ${c}`}</div>
            <div className={`font-semibold tabular-nums leading-tight ${i === 0 ? "text-[20px]" : "text-[16px]"}`}>{money(v, c, i > 0)}</div>
          </div>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted">
        {counted.map((x) => `${x.label} ${fmt(x.shown[0])}${times(x, people, years) > 1 ? ` × ${times(x, people, years)}` : ""}`).join(" + ")}
        {theirs > 0 && local && <> · Your employer also pays about {money(theirs, local, false)}.</>}
      </p>
      {(missing.length > 0 || optional.length > 0) && (
        <p className="mt-1 text-xs text-amber-800">
          Not in the total: {[...missing.map((x) => `${x.label} (amount not confirmed)`), ...optional.map((x) => `${x.label} (only in some cases)`)].join("; ")}.
        </p>
      )}
      <details className="mt-3" open={f.items.length <= 2}>
        <summary className="cursor-pointer select-none text-xs font-medium text-teal-700 hover:underline">Every charge ({f.items.length}), who pays it, and notes</summary>
        <table className="mt-2 w-full text-[13px]">
          <tbody>
            {f.items.map((x) => (
              <tr key={x.label} className="border-t border-line/70 align-top">
                <td className="py-2 pr-3">
                  <div className={x.main ? "font-semibold" : ""}>{x.label} {PER[x.per] ? <span className="text-xs font-normal text-muted">{PER[x.per]}</span> : null}</div>
                  <div className="text-xs text-muted">
                    {x.main ? "The application fee. " : ""}{x.who === "employer" ? "Paid by the employer. " : ""}{x.optional ? "Only in some cases. " : ""}{x.note}
                  </div>
                </td>
                <td className="py-2 text-right">
                  {x.amount == null ? <span className="text-faint">Not confirmed</span> : (
                    <span className="flex flex-col items-end tabular-nums">
                      {x.shown.map((s, i) => <span key={s.currency} className={`whitespace-nowrap ${i === 0 ? "font-semibold" : "text-xs text-muted"}`}>{i > 0 && "≈ "}{fmt(s)}</span>)}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      {f.note && <p className="mt-2 flex gap-2 text-xs text-muted"><Info className="mt-px size-3.5 shrink-0 text-sky-600" />{f.note}</p>}
      <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] text-faint">
        {f.source && <a className="text-teal-700 hover:underline" href={f.source} target="_blank" rel="noreferrer">Official fee page</a>}
        {f.checked && <span>checked {day(f.checked)}</span>}
        <span>· Other currencies converted at {f.rates_as_of ? `rates of ${day(f.rates_as_of)}` : "recent rates"}: what you pay depends on the day and your bank.</span>
      </p>
      {!f.home && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">To see fees in your own currency: <Answer need="home_country" ctx={ctx} compact /></div>
      )}
    </div>
  );
}

function Thresholds({ rows }: { rows: Threshold[] }) {
  return (
    <div className="mt-4 overflow-x-auto rounded-2xl ring-1 ring-inset ring-line">
      <table className="w-full text-[13px]">
        <thead className="bg-canvas text-left text-xs text-muted"><tr><th className="px-3 py-2">Country</th><th className="px-3 py-2">Blue Card minimum pay</th><th className="px-3 py-2">Reduced (shortage, graduates)</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.country} className="border-t border-line/70">
              <td className="px-3 py-1.5">{flag(r.country)} <span className="ml-1">{countryName(r.country)}</span></td>
              <td className="px-3 py-1.5 tabular-nums" title={r.note}>
                {r.amount == null ? <span className="text-faint">Not confirmed</span>
                  : r.source ? <a className="text-teal-700 hover:underline" href={r.source} target="_blank" rel="noreferrer">{money(r.amount, r.currency!)} a {r.per}</a>
                    : `${money(r.amount, r.currency!)} a ${r.per}`}
                {r.amount != null && r.verified && r.verified !== "official" && <span className="ml-1 text-[11px] text-amber-700">({r.verified === "search" ? "via search" : "unconfirmed"})</span>}
              </td>
              <td className="px-3 py-1.5 tabular-nums">{r.reduced && r.currency ? money(r.reduced, r.currency) : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const ORDER: Record<Status, number> = { not_met: 0, unknown: 1, met: 2 };
const GROUP: Record<Status, { label: string; tone: string }> = {
  not_met: { label: "Not met", tone: "text-rose-700" },
  unknown: { label: "To answer", tone: "text-amber-700" },
  met: { label: "You meet", tone: "text-emerald-700" },
};
const Key = ({ c, l }: { c: string; l: string }) => <span className="inline-flex items-center gap-1.5"><span className={`size-2 rounded-full ${c}`} />{l}</span>;

function tally(rows: Requirement[]) {
  const n = (s: Status) => rows.filter((r) => r.status === s).length;
  return { met: n("met"), open: n("unknown"), no: n("not_met"), all: rows.length };
}

function TallyLine({ rows, lead }: { rows: Requirement[]; lead?: string }) {
  const c = tally(rows);
  return (
    <p className="text-xs text-muted">
      {lead}<b className="font-semibold text-ink">{c.met} of {c.all}</b> met
      {c.open > 0 && <> · {c.open} to answer</>}
      {c.no > 0 && <> · <span className="text-rose-700">{c.no} not met</span></>}
    </p>
  );
}

/** Where you stand, at the top of the card: your points against the pass mark, or the
 *  requirements you meet out of all of them (every one is needed). */
/** A score against the mark to cross: green once past it, red while short, amber for what
 *  unknown answers could still add; a dark marker, with its number, at the mark. */
function MarkBar({ value, could, mark, max, small }: { value: number; could: number; mark: number; max: number; small?: boolean }) {
  const top = Math.max(max, mark, could) * (mark >= Math.max(max, could) ? 1.05 : 1);
  const pct = (n: number) => `${Math.min(100, (n / (top || 1)) * 100)}%`;
  const passed = value >= mark;
  return (
    <div className={`relative ${small ? "mt-2" : "mt-5"}`}>
      <div className={`relative overflow-hidden rounded-full bg-line ${small ? "h-1.5" : "h-2.5"}`}>
        <div className="absolute inset-y-0 left-0 bg-amber-300" style={{ width: pct(could) }} />
        <div className={`absolute inset-y-0 left-0 ${passed ? "bg-emerald-500" : "bg-rose-500"}`} style={{ width: pct(value) }} />
      </div>
      <div className={`absolute w-0.5 -translate-x-1/2 rounded bg-ink ${small ? "-top-1 h-3.5" : "-top-1.5 h-[22px]"}`} style={{ left: pct(mark) }} title={`Mark to cross: ${mark}`} />
      {!small && <span className="absolute -top-5 -translate-x-1/2 whitespace-nowrap text-[11px] font-medium text-ink" style={{ left: pct(mark) }}>{mark}</span>}
    </div>
  );
}

/** Where you stand, at the top of the card: your points against the pass mark, or the
 *  requirements you meet against all of them (every one is needed). */
function Standing({ p, rows }: { p: Program; rows: Requirement[] }) {
  const pts = p.points;
  const c = tally(rows);
  if (!pts && !rows.length) return null;
  const value = pts ? pts.total : c.met;
  const mark = pts ? pts.pass : c.all;
  const could = pts ? pts.could : c.met + c.open;
  const max = pts ? pts.max : c.all;
  const passed = value >= mark;
  const unit = pts ? "points" : "requirements met";
  return (
    <div className="mt-4 rounded-2xl bg-canvas p-4 ring-1 ring-inset ring-line">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-[28px] font-semibold leading-none tabular-nums">{value}</span>
        <span className="text-sm text-muted">{pts ? `points · pass mark ${mark}` : `of ${mark} requirements met · all ${mark} needed`}</span>
        <span className={`ml-auto text-xs font-medium ${passed ? "text-emerald-700" : "text-rose-700"}`}>
          {passed ? (pts ? `${value - mark} above the mark` : "All met") : `${mark - value} short of the mark`}
        </span>
      </div>
      <MarkBar value={value} could={could} mark={mark} max={max} />
      <div className="mt-2 flex flex-wrap justify-between gap-2 text-[11px] text-faint">
        <span className="flex flex-wrap gap-x-3">
          <Key c={passed ? "bg-emerald-500" : "bg-rose-500"} l={passed ? `Your ${unit}` : `Your ${unit}, short`} />
          <Key c="bg-ink" l={pts ? `Pass mark ${mark}` : `Mark: all ${mark}`} />
          {could > value && <Key c="bg-amber-300" l={pts ? `Up to ${could} once the unknowns are known` : `${c.open} still to answer`} />}
          {!pts && c.no > 0 && <span className="text-rose-700">{c.no} not met</span>}
        </span>
        {pts && <span>{pts.max} at most</span>}
      </div>
      {pts && rows.length > 0 && <div className="mt-2 border-t border-line pt-2"><TallyLine rows={rows} lead="Also needed: " /></div>}
    </div>
  );
}

/** Every requirement, gaps first: what is not met, then what needs an answer (the question
 *  opens on a click), then what you meet, with the proof under each. */
function Checklist({ p, rows, ctx }: { p: Program; rows: Requirement[]; ctx: Ctx }) {
  const [open, setOpen] = useState<string | null>(null);
  const sorted = [...rows].sort((a, b) => ORDER[a.status] - ORDER[b.status]);
  return (
    <section className="mt-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-[13px] font-semibold">{p.points ? "Also needed" : "Requirements"}</h4>
        <TallyLine rows={rows} />
      </div>
      <ul className="mt-1 divide-y divide-line/70">
        {sorted.map((r, i) => {
          const { icon: Icon, tone, label } = ICON[r.status];
          const first = i === 0 || sorted[i - 1].status !== r.status;
          const group = first ? <li key={`h-${r.status}`} className={`pb-1 pt-3 text-[11.5px] font-semibold uppercase tracking-wide ${GROUP[r.status].tone}`}>{GROUP[r.status].label} ({rows.filter((x) => x.status === r.status).length})</li> : null;
          const mark = `mark:${p.id}/${r.id}`;
          const marked = mark.slice(5) in ctx.view.answers.marks;
          const need = r.needs[0] ?? (marked || r.markable ? mark : null);
          const asking = open === r.id;
          const canAnswer = !!need && (r.status === "unknown" || marked);
          return [group,
            <li key={r.id} className={`flex gap-3 py-2.5 ${first ? "!border-t-0" : ""}`}>
              <Icon className={`mt-0.5 size-4 shrink-0 ${tone}`} aria-label={label} />
              <div className="min-w-0 flex-1 text-[13px]">
                <div className={r.status === "met" ? "text-muted" : ""}>{r.text}</div>
                <div className="mt-0.5 text-xs text-muted">
                  {r.why} <span className="text-faint">· {BY[r.by]}</span>
                  {canAnswer && !asking && (
                    <button className="ml-2 font-medium text-teal-700 hover:underline" onClick={() => setOpen(r.id)}>
                      {r.status === "unknown" ? "Answer" : "Change"}
                    </button>
                  )}
                </div>
                {canAnswer && asking && (
                  <div className="mt-1.5 flex flex-wrap items-center gap-2">
                    <Answer need={need!} ctx={ctx} />{r.needs[1] && <Answer need={r.needs[1]} ctx={ctx} />}
                    <button className="text-xs text-faint hover:text-ink" onClick={() => setOpen(null)}>Close</button>
                  </div>
                )}
              </div>
            </li>];
        })}
      </ul>
    </section>
  );
}

type TabKey = "stand" | "docs" | "fees";
const TABS: [TabKey, string][] = [["stand", "Where you stand"], ["docs", "Documents"], ["fees", "Fees & help"]];
const STAGE: Record<Doc["stage"], string> = { before: "Get it before you apply", apply: "With the application", appointment: "At the appointment", arrival: "After you arrive" };
const HOW: Record<string, string> = { apostille: "ending with an apostille", legalisation: "ending with legalisation by the embassy", destination: "as the destination asks" };
const VERDICT: Record<Review["verdict"], [string, string]> = {
  ready: ["Ready to submit", "text-emerald-700"], fix: ["Needs fixes", "text-amber-700"],
  wrong_document: ["Not the right document", "text-rose-700"], unreadable: ["Couldn't be read", "text-rose-700"],
};
const SEV: Record<Issue["severity"], string> = { high: "bg-rose-500", medium: "bg-amber-400", low: "bg-line" };
const APPLIES: Record<Help["applies"], [string, string]> = {
  yes: ["Applies to you", "bg-emerald-50 text-emerald-700 ring-emerald-200"], ask: ["Ask your employer or sponsor", "bg-sky-50 text-sky-700 ring-sky-200"],
  check: ["Check if it fits you", "bg-amber-50 text-amber-700 ring-amber-200"], no: ["Not for you", "bg-black/[.03] text-faint ring-line"],
};

function docState(d: Doc): [string, string] {
  if (d.review) return [`AI ${d.review.score}/10`, d.review.verdict === "ready" ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : d.review.score >= 6 ? "bg-amber-50 text-amber-700 ring-amber-200" : "bg-rose-50 text-rose-700 ring-rose-200"];
  if (d.file) return ["Added · not reviewed", "bg-sky-50 text-sky-700 ring-sky-200"];
  if (d.group === "employer") return ["Employer provides", "bg-black/[.03] text-muted ring-line"];
  if (d.required !== true) return [d.required.startsWith("Recommended") ? "Recommended" : d.required.startsWith("Optional") ? "Optional" : "Only in some cases", "bg-black/[.03] text-muted ring-line"];
  return [d.group === "form" ? "To fill in" : d.group === "letter" ? "To write" : "Missing", "bg-rose-50 text-rose-700 ring-rose-200"];
}

const GROUPS: { key: Doc["group"]; title: string; hint: string }[] = [
  { key: "form", title: "Forms to fill in", hint: "Fill them in, then add the completed copy for the AI to check every answer." },
  { key: "letter", title: "Letters you write", hint: "Write them in your own words, then add them: the AI checks how well they make your case and suggests improvements." },
  { key: "document", title: "Documents to gather", hint: "Add each one: the AI checks it against what this programme asks and your other documents." },
  { key: "employer", title: "From your employer or an office", hint: "Ask for these; add them when you have them." },
];
/** The group the server gives; worked out here too, so a page newer than its server still lists everything. */
const groupOf = (d: Doc): Doc["group"] => d.who && d.who !== "you" ? "employer"
  : d.group === "form" || d.group === "letter" ? d.group
    : d.kind === "application_form" ? "form" : d.kind === "motivation_letter" ? "letter" : "document";
const keyOf = (p: Program, d: Doc) => (d.group === "form" || d.group === "letter" || d.kind === "other" ? `${p.id}/${d.id}` : d.kind);

/** Add a file, or use one already among your documents. A passport or degree serves every
 *  programme; a form or letter belongs to this programme alone. */
function DocFile({ p, d, ctx, library }: { p: Program; d: Doc; ctx: Ctx; library: { name: string }[] }) {
  const input = useRef<HTMLInputElement>(null);
  const [sending, setSending] = useState(false);
  const toast = useToast();
  const key = keyOf(p, d);
  const send = async (file: File) => {
    setSending(true);
    try {
      const added = await api<{ name: string; warning?: string | null }>("/documents", { name: file.name, data: await readFile(file), folder: "Visa" });
      await ctx.save({ visa_docs: { [key]: added.name || file.name } });
      toast(added.warning || "Added. Now ask the AI to review it.", added.warning ? "error" : undefined);
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setSending(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
      <input ref={input} type="file" hidden accept=".pdf,.docx,.txt,.md" onChange={(e) => e.target.files?.[0] && send(e.target.files[0])} />
      <button className="btn btn-ghost h-7 px-2.5 text-xs" disabled={sending || ctx.busy} onClick={() => input.current?.click()}>
        {sending ? <Spinner className="size-3" /> : <FileUp className="size-3.5" />}{d.file ? "Replace the file" : "Add the file"}
      </button>
      {library.length > 0 && (
        <select className="h-7 max-w-[220px] rounded-lg bg-white px-2 text-xs ring-1 ring-inset ring-line" value=""
          disabled={ctx.busy} onChange={(e) => e.target.value && ctx.save({ visa_docs: { [key]: e.target.value } })}>
          <option value="">{d.file ? "Use another of your documents…" : "Or use one of your documents…"}</option>
          {library.map((x) => <option key={x.name} value={x.name}>{x.name}</option>)}
        </select>
      )}
      {d.file && <span className="truncate" title={d.file}>{d.file}</span>}
    </div>
  );
}

function ReviewBox({ r }: { r: Review }) {
  const [label, tone] = VERDICT[r.verdict];
  return (
    <div className="rounded-xl bg-white p-3 ring-1 ring-inset ring-line">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="text-[18px] font-semibold tabular-nums">{r.score}<span className="text-sm text-faint">/10</span></span>
        <span className={`text-xs font-semibold ${tone}`}>{label}</span>
        <span className="ml-auto text-[11px] text-faint">AI review · {day(r.at)}</span>
      </div>
      <p className="mt-1 text-xs text-muted">{r.summary}</p>
      {r.issues.length > 0 && (
        <ol className="mt-2 space-y-1.5">
          {r.issues.map((x, i) => (
            <li key={i} className="flex gap-2 text-xs">
              <span className={`mt-1 size-2 shrink-0 rounded-full ${SEV[x.severity]}`} title={x.severity} />
              <span><span className="text-ink">{x.problem}</span> <span className="text-muted">→ {x.fix}</span></span>
            </li>
          ))}
        </ol>
      )}
      {r.strengths.length > 0 && <p className="mt-2 text-xs text-emerald-800">Good: {r.strengths.join("; ")}.</p>}
    </div>
  );
}

/** The AI part of one document: what it will do, the button, and its last review. */
function AIPart({ p, x, ctx }: { p: Program; x: Doc; ctx: Ctx }) {
  const key = `${p.id}/${x.id}`;
  const busy = ctx.checking === key;
  return (
    <div className="rounded-xl bg-violet-50/60 p-3 ring-1 ring-inset ring-violet-200/70">
      <div className="flex flex-wrap items-center gap-2">
        <Sparkles className="size-3.5 text-violet-600" />
        <span className="text-xs font-semibold text-ink">AI evaluation</span>
        {x.file && (
          <button className="btn btn-ghost ml-auto h-7 px-2.5 text-xs" disabled={ctx.busy || !!ctx.checking} onClick={() => ctx.review(p.id, x.id)}>
            {busy ? <><Spinner className="size-3" />Reviewing, about a minute…</> : <>{x.review ? "Review again" : "Review with AI"}</>}
          </button>
        )}
      </div>
      {!x.file && <p className="mt-1 text-xs text-muted">Add the {x.group === "form" ? "completed form" : x.group === "letter" ? "letter" : "file"} and the strongest AI model reads it against what {p.name} asks, your profile and your other documents: a score out of 10, what to fix, and how.</p>}
      {x.review_stale && !x.review && <p className="mt-1 text-xs text-amber-700">The file changed since the last review: review it again.</p>}
      {x.review && <div className="mt-2"><ReviewBox r={x.review} /></div>}
    </div>
  );
}

/** What to hand in for this programme, in four groups (forms, letters, documents, the
 *  employer's), each with where it goes, how to attest it, and the AI's evaluation. */
function DocsTab({ p, d, ctx }: { p: Program; d: Docs; ctx: Ctx }) {
  const [open, setOpen] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const { data: lib } = useApi<{ documents: { name: string }[] }>("/documents");
  const library = lib?.documents ?? [];
  const added = d.items.filter((x) => x.file);
  const reviewed = added.filter((x) => x.review);
  const waiting = added.filter((x) => !x.review);
  const serious = reviewed.reduce((n, x) => n + x.review!.issues.filter((i) => i.severity === "high").length, 0);
  const average = reviewed.length ? Math.round((reviewed.reduce((n, x) => n + x.review!.score, 0) / reviewed.length) * 10) / 10 : null;
  const reviewAll = async () => {
    setRunning(true);
    for (const x of waiting) await ctx.review(p.id, x.id, true);
    setRunning(false);
  };
  const order = (x: Doc) => (x.required !== true ? 2 : x.file ? 1 : 0);
  return (
    <section className="mt-4">
      <div className="grid gap-3 md:grid-cols-2">
        {d.submit && (
          <div className="rounded-2xl bg-canvas p-4 text-[13px] ring-1 ring-inset ring-line">
            <div className="font-semibold">How you apply</div>
            <div className="mt-1 text-muted">{d.submit.how}</div>
            <div className="mt-0.5 text-xs text-muted">{d.submit.where}</div>
            {d.submit.url && <a className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-teal-700 hover:underline" href={d.submit.url} target="_blank" rel="noreferrer">Where to apply <ExternalLink className="size-3" /></a>}
          </div>
        )}
        <div className="rounded-2xl bg-violet-50/60 p-4 text-[13px] ring-1 ring-inset ring-violet-200/70">
          <div className="flex items-center gap-2 font-semibold"><Sparkles className="size-4 text-violet-600" />AI evaluation of your documents</div>
          <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
            <span><b className="font-semibold text-ink">{added.length}</b> added</span>
            <span><b className="font-semibold text-ink">{reviewed.length}</b> reviewed</span>
            {average != null && <span>average <b className="font-semibold text-ink">{average}/10</b></span>}
            {serious > 0 && <span className="text-rose-700">{serious} serious {serious === 1 ? "issue" : "issues"} to fix</span>}
          </div>
          {waiting.length > 0 ? (
            <button className="btn btn-primary mt-2.5 h-8 text-xs" disabled={running || ctx.busy || !!ctx.checking} onClick={reviewAll}>
              {running ? <><Spinner className="size-3.5" />Reviewing {waiting.length}…</> : <><Sparkles className="size-3.5" />Review {waiting.length === 1 ? "the added document" : `all ${waiting.length} added`}</>}
            </button>
          ) : (
            <p className="mt-1.5 text-xs text-muted">{added.length ? "Every added document has been reviewed. Replace a file to review it again." : "Add a form, letter or document below: the strongest AI model checks it against what this programme asks and says exactly what to fix."}</p>
          )}
        </div>
      </div>
      {!d.origin && <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">To see how to attest documents from your home country: <Answer need="home_country" ctx={ctx} compact /></div>}
      {d.about && <p className="mt-3 flex gap-2 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-800"><AlertTriangle className="mt-px size-3.5 shrink-0" />{d.about}</p>}
      {GROUPS.map((g) => {
        const rows = d.items.map((x) => ({ ...x, group: groupOf(x) })).filter((x) => x.group === g.key).sort((a, b) => order(a) - order(b));
        if (!rows.length) {
          const theirs = g.key === "form" && d.items.some((x) => groupOf(x) === "employer" && x.kind === "application_form");
          return theirs ? (
            <div key={g.key} className="mt-5">
              <h4 className="text-[13px] font-semibold">{g.title} <span className="font-normal text-faint">(0)</span></h4>
              <p className="text-xs text-muted">None for you: your employer or sponsor files the application forms, listed under From your employer or an office.</p>
            </div>
          ) : null;
        }
        const mine = rows.filter((x) => x.required === true && g.key !== "employer");
        return (
          <div key={g.key} className="mt-5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h4 className="text-[13px] font-semibold">{g.title} <span className="font-normal text-faint">({rows.length})</span></h4>
              {mine.length > 0 && <span className="text-xs text-muted"><b className="font-semibold text-ink">{mine.filter((x) => x.file).length} of {mine.length}</b> added</span>}
            </div>
            <p className="text-xs text-faint">{g.hint}</p>
            <ul className="mt-1 divide-y divide-line/70">
              {rows.map((x) => {
                const [state, tone] = docState(x);
                const on = open === x.id;
                return (
                  <li key={x.id} className="py-2">
                    <button className="flex w-full items-center gap-3 py-1 text-left text-[13px]" onClick={() => setOpen(on ? null : x.id)} aria-expanded={on}>
                      <span className={`min-w-0 flex-1 ${g.key === "employer" ? "text-muted" : ""}`}>{x.name}
                        {x.required !== true && <span className="block text-xs text-faint">{x.required}</span>}
                      </span>
                      {x.review && <Sparkles className="size-3.5 shrink-0 text-violet-500" />}
                      <span className={`chip shrink-0 ring-1 ring-inset ${tone}`}>{state}</span>
                      {g.key !== "employer" && !on
                        ? <span className="inline-flex shrink-0 items-center gap-1 text-xs font-medium text-teal-700"><FileUp className="size-3.5" />{x.file ? "Open" : "Add file"}</span>
                        : <span className="text-faint">{on ? "▴" : "▾"}</span>}
                    </button>
                    {on && (
                      <div className="space-y-2 pb-2 pl-0.5 text-xs text-muted">
                        {x.form && <p><b className="font-semibold text-ink">Form</b> · {x.form}{x.online != null && <span className="text-faint"> · {x.online ? "filled in online" : "on paper or PDF"}</span>}</p>}
                        {x.url && <a className="inline-flex items-center gap-1 font-medium text-teal-700 hover:underline" href={x.url} target="_blank" rel="noreferrer">{x.group === "form" ? "Open the form" : "Official guidance"} <ExternalLink className="size-3" /></a>}
                        <p><b className="font-semibold text-ink">{x.group === "letter" ? "Should cover" : "Must show"}</b> · {x.must_show}</p>
                        {(x.language || x.length) && <p><b className="font-semibold text-ink">Format</b> · {[x.language, x.length].filter(Boolean).join(", ")}</p>}
                        <p><b className="font-semibold text-ink">Where</b> · {x.where} <span className="text-faint">· {STAGE[x.stage] ?? x.stage}</span></p>
                        {x.translation && <p><b className="font-semibold text-ink">Translation</b> · {x.translation}</p>}
                        {x.note && <p>{x.note}</p>}
                        {x.route && (x.route.known && x.route.steps?.length ? (
                          <div className="rounded-xl bg-canvas p-3 ring-1 ring-inset ring-line">
                            <div className="font-semibold text-ink">Attest it in {d.origin_name ?? "your home country"} · {x.route.steps.length} steps, {HOW[x.route.how ?? ""] ?? ""}</div>
                            <ol className="mt-1.5 space-y-1">
                              {x.route.steps.map((s, i) => (
                                <li key={i} className="flex gap-2"><span className="grid size-4 shrink-0 place-items-center rounded-full bg-line text-[10px] font-semibold text-ink">{i + 1}</span>
                                  <span>{s.url ? <a className="hover:underline" href={s.url} target="_blank" rel="noreferrer">{s.step}</a> : s.step}</span></li>
                              ))}
                            </ol>
                            {x.route.note && <p className="mt-1.5">{x.route.note}</p>}
                            {x.route.verified && x.route.verified !== "official" && <p className="mt-1.5 text-amber-700">{x.route.verified === "general"
                              ? `The general rule from the Hague Apostille table: ask ${d.origin_name ?? "your country"}'s foreign ministry for the exact office and fee before you go.`
                              : <>From {x.route.verified === "search" ? "search results of the official sites" : "a secondary source"}: check with the office before you go.</>}</p>}
                          </div>
                        ) : (
                          <p className="rounded-xl bg-amber-50 px-3 py-2 text-amber-800">{d.origin_name
                            ? `This must be attested in ${d.origin_name}: ask its foreign ministry how to apostille or legalise it for ${p.country_name ?? "this country"}.`
                            : "This must be attested in the country that issued it. Say where you live under Where you stand, and Visaly shows the steps."}</p>
                        ))}
                        <DocFile p={p} d={x} ctx={ctx} library={library} />
                        <AIPart p={p} x={x} ctx={ctx} />
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
      {d.note && <p className="mt-4 flex gap-2 text-xs text-muted"><Info className="mt-px size-3.5 shrink-0 text-sky-600" />{d.note}</p>}
      <p className="mt-3 flex flex-wrap gap-x-2 text-[11.5px] text-faint">
        {d.source && <a className="text-teal-700 hover:underline" href={d.source} target="_blank" rel="noreferrer">Official checklist</a>}
        {d.checked && <span>checked {day(d.checked)}</span>}
        {d.verified && d.verified !== "official" && <span className="text-amber-700">· {d.verified === "search" ? "via search of the official site" : "from a secondary source"}</span>}
        <span>· The AI reads only the files you add, when you ask.</span>
      </p>
    </section>
  );
}

/** Ways to pay less, or to have someone else pay, each marked for you. */
function HelpList({ items }: { items: Help[] }) {
  return (
    <section className="mt-5">
      <h4 className="text-[13px] font-semibold">Ways to pay less</h4>
      {items.length === 0 ? <p className="mt-1 text-xs text-muted">No official waiver, reduction or sponsorship was found for this programme.</p> : (
        <ul className="mt-1 divide-y divide-line/70">
          {[...items].sort((a, b) => ["yes", "ask", "check", "no"].indexOf(a.applies) - ["yes", "ask", "check", "no"].indexOf(b.applies)).map((h) => {
            const [label, tone] = APPLIES[h.applies];
            return (
              <li key={h.title} className="py-2.5 text-[13px]">
                <div className="flex items-start gap-2">
                  <span className={`min-w-0 flex-1 ${h.applies === "no" ? "text-muted" : "font-medium"}`}>{h.title}</span>
                  <span className={`chip shrink-0 ring-1 ring-inset ${tone}`}>{label}</span>
                </div>
                <p className="mt-0.5 text-xs text-muted">{h.detail}{h.who_qualifies ? ` Who: ${h.who_qualifies}.` : ""}
                  {h.source && <> <a className="text-teal-700 hover:underline" href={h.source} target="_blank" rel="noreferrer">Source</a></>}</p>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function ProgramCard({ p, ctx }: { p: Program; ctx: Ctx }) {
  const [tab, setTab] = useState<TabKey>("stand");
  const scored = new Set(p.points?.factors.map((f) => f.id));
  const shown = p.requirements.filter((r) => !scored.has(r.id));
  return (
    <article id={`programme-${p.id}`} className="card scroll-mt-6 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-[16px] font-semibold">{p.name}</h3>
          <p className="mt-1 text-[13px] text-muted">{p.summary}</p>
        </div>
        {!p.overview && <span className={`chip ${TONE[p.verdict]}`}>{p.verdict_label}</span>}
      </div>
      {(p.stale || (p.verified && p.verified !== "official")) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {p.stale && <span className="chip bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-200"><AlertTriangle className="size-3" />Checked over 6 months ago: rules may have changed</span>}
          {p.verified && p.verified !== "official" && <span className="chip bg-amber-50 text-amber-700 ring-1 ring-inset ring-amber-200" title={CHECKED[p.verified]}><AlertTriangle className="size-3" />{p.verified === "search" ? "Figures via search of the official site" : "Partly unconfirmed"}</span>}
        </div>
      )}
      {!p.overview && (p.documents || p.fees) && (
        <div role="tablist" className="mt-4 flex gap-1 border-b border-line">
          {TABS.filter(([k]) => k === "stand" || (k === "docs" ? !!p.documents : !!p.fees)).map(([k, label]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
              className={`-mb-px border-b-2 px-3 py-2 text-[13px] transition ${tab === k ? "border-ink font-semibold text-ink" : "border-transparent text-muted hover:text-ink"}`}>
              {label}
              {k === "docs" && p.documents && p.documents.needed > 0 && (
                <span className={`ml-1.5 rounded-full px-1.5 py-px text-[10.5px] font-semibold ${p.documents.ready >= p.documents.needed ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
                  {p.documents.ready}/{p.documents.needed}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
      {tab === "docs" && p.documents && <DocsTab p={p} d={p.documents} ctx={ctx} />}
      {tab === "fees" && <>{p.fees && <FeeBox f={p.fees} ctx={ctx} />}<HelpList items={p.fee_help ?? []} /></>}
      {tab === "stand" && <>
      {!p.overview && <Standing p={p} rows={shown} />}
      {p.points && <Points p={p} ctx={ctx} />}
      {p.ranking && <CRS r={p.ranking} ctx={ctx} />}
      {p.overview && p.fees && <FeeBox f={p.fees} ctx={ctx} />}
      {p.thresholds?.length ? <Thresholds rows={p.thresholds} /> : null}
      {shown.length > 0 && <Checklist p={p} rows={shown} ctx={ctx} />}
      {p.ai_stale && <p className="mt-3 rounded-xl bg-amber-50 px-3 py-2 text-xs text-amber-800">Your facts changed after the AI's last check, so its answers are not used: check again.</p>}
      </>}
      {p.note && <p className="mt-3 flex gap-2 rounded-xl bg-sky-50/70 px-3 py-2 text-xs text-ink/75"><Info className="mt-px size-3.5 shrink-0 text-sky-600" />{p.note}</p>}
      <footer className="mt-4 flex flex-wrap items-center gap-3 border-t border-line pt-3 text-xs text-muted">
        <a href={p.source} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-teal-700 hover:underline">
          Official page <ExternalLink className="size-3" />
        </a>
        <span>Checked {day(p.last_checked)}</span>
        {p.has_ai && (
          <button className="btn btn-ghost ml-auto h-8 text-xs" disabled={ctx.busy || ctx.checking === p.id} onClick={() => ctx.check(p.id)}>
            {ctx.checking === p.id ? <Spinner className="size-3.5" /> : <Sparkles className="size-3.5" />}
            {p.ai_at && !p.ai_stale ? "Check again with AI" : "Check with AI"}
          </button>
        )}
      </footer>
    </article>
  );
}

/** Scrolls the country row sideways, and only sideways, so the chosen country is in view. */
function keepInRow(el: HTMLElement | null) {
  const row = el?.parentElement;
  if (!el || !row) return;
  if (el.offsetLeft < row.scrollLeft || el.offsetLeft + el.offsetWidth > row.scrollLeft + row.clientWidth) {
    row.scrollLeft = el.offsetLeft - row.clientWidth / 2 + el.offsetWidth / 2;
  }
}

/** Visa search: countries, their work-visa programmes, where the candidate stands, the three
 *  routes that fit best, and what Visaly still needs to know. */
export default function Visa() {
  const { data, error, loading, setData } = useApi<View>("/visa");
  const [params, setParams] = useSearchParams();
  const [busy, setBusy] = useState(false);
  const [checking, setChecking] = useState<string | null>(null);
  const toast = useToast();

  if (loading && !data) return <div className="grid place-items-center py-24"><Spinner /></div>;
  if (error || !data) return <Empty title="Visa search didn't load">{error ? plainError(error) : null}</Empty>;

  const save = async (change: Record<string, unknown>) => {
    setBusy(true);
    try { setData(await api<View>("/visa/answers", change)); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };
  const check = async (id: string) => {
    setChecking(id);
    try { setData(await api<View>(`/visa/${id}/check`, {})); toast("The AI read your facts against this programme."); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setChecking(null); }
  };
  const review = async (programme: string, doc: string, quiet?: boolean) => {
    setChecking(`${programme}/${doc}`);
    try { setData(await api<View>(`/visa/${programme}/documents/${doc}/review`, {})); if (!quiet) toast("The AI reviewed your document."); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setChecking(null); }
  };
  const ctx: Ctx = { view: data, save, check, busy, checking, review };
  const open = (country: string, id: string) => {
    setParams({ country, programme: id }, { replace: true });
    setTimeout(() => document.getElementById("visa-browser")?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
  };

  const chosen = data.countries.find((c) => c.code === params.get("country")) ?? data.countries[0];
  const offerable = chosen.programs.some((p) => p.needs_offer && !p.overview);
  const picked = chosen.programs.find((p) => p.id === params.get("programme"))
    ?? [...chosen.programs].sort((a, b) => b.fit - a.fit)[0];

  return (
    <div>
      <PageHeader title="Visa search" sub="Work visas by country, what each one asks for, and how you stand, worked out from your own documents and answers." />
      <Disclaimer view={data} />
      {!data.has_profile && (
        <div className="mb-6 rounded-2xl bg-white px-4 py-3 text-[13px] text-muted ring-1 ring-inset ring-line">
          Visaly has no confirmed profile yet, so most scores are unknown. Confirm what Visaly knows about you on the Documents page.
        </div>
      )}
      <div className="grid gap-6">
        <TopRoutes view={data} open={open} />
        <Needs ctx={ctx} />
        <About ctx={ctx} />
      </div>

      <div id="visa-browser" className="mt-6 scroll-mt-6">
        <nav aria-label="Countries" className="relative -mx-1 flex gap-2 overflow-x-auto px-1 pb-3">
          {data.countries.map((c) => {
            const v = best(c);
            const on = c.code === chosen.code;
            return (
              <button key={c.code} onClick={() => setParams({ country: c.code }, { replace: true })} aria-pressed={on}
                ref={on ? keepInRow : undefined}
                className={`flex shrink-0 items-center gap-2 rounded-full px-3.5 py-1.5 text-[13px] ring-1 ring-inset transition ${on ? "bg-ink font-semibold text-white ring-ink" : "bg-white text-ink/80 ring-line hover:text-ink"}`}>
                {flag(c.code)}
                <span>{c.name}</span>
                <span className={`text-[11px] ${on ? "text-white/70" : "text-faint"}`}>{c.programs.length}</span>
                {c.target && <span className={`text-[10px] font-semibold uppercase tracking-wide ${on ? "text-teal-200" : "text-teal-700"}`} title="One of the countries you search">Yours</span>}
                {c.code !== "EU" && <span className={`size-2 rounded-full ${DOT[v]}`} title={c.programs.find((p) => p.verdict === v)?.verdict_label} />}
              </button>
            );
          })}
        </nav>

        <div className="mb-4 mt-2 flex flex-wrap items-center gap-3">
          <h2 className="flex items-center gap-2 text-[20px] font-semibold">{flag(chosen.code)} {chosen.name}</h2>
          {offerable && data.questions[`offer:${chosen.code}`] && (
            <span className="ml-auto flex flex-wrap items-center gap-2 text-[13px] text-muted">Job offer here? <Answer need={`offer:${chosen.code}`} ctx={ctx} compact /></span>
          )}
        </div>

        <div className="grid gap-5 md:grid-cols-[260px_minmax(0,1fr)]">
          <nav aria-label={`Programmes in ${chosen.name}`} className="flex flex-col gap-1.5 md:sticky md:top-4 md:self-start">
            {chosen.programs.map((p) => {
              const on = p.id === picked?.id;
              const met = p.requirements.filter((r) => r.status === "met").length;
              return (
                <button key={p.id} onClick={() => setParams({ country: chosen.code, programme: p.id }, { replace: true })} aria-pressed={on}
                  className={`rounded-xl px-3.5 py-2.5 text-left transition ${on ? "bg-white shadow-sm ring-1 ring-teal-600/40" : "hover:bg-black/[.03]"}`}>
                  <div className="text-[13.5px] font-semibold leading-snug">{p.name}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                    {!p.overview && <span className={`chip ${TONE[p.verdict]}`}>{p.verdict_label}</span>}
                    {p.points ? <span className="tabular-nums">{p.points.total} of {p.points.pass} points</span>
                      : !p.overview && <span className="tabular-nums">{met} of {p.requirements.length} met</span>}
                    {(() => { const m = p.fees?.items.find((x) => x.main); return m && m.amount != null
                      ? <span className="tabular-nums">· Fee {fmt(m.shown[0])}</span> : null; })()}
                  </div>
                  {!p.overview && (() => {
                    const open = p.requirements.filter((r) => r.status === "unknown").length;
                    return p.points
                      ? <MarkBar small value={p.points.total} could={p.points.could} mark={p.points.pass} max={p.points.max} />
                      : p.requirements.length ? <MarkBar small value={met} could={met + open} mark={p.requirements.length} max={p.requirements.length} /> : null;
                  })()}
                </button>
              );
            })}
          </nav>
          <section className="min-w-0">
            {picked && <ProgramCard key={picked.id} p={picked} ctx={ctx} />}
          <p className="mt-4 flex items-center gap-1.5 text-xs text-faint"><MinusCircle className="size-3.5" />Points marked “not counted” are ones Visaly cannot read from your documents; they can only add to your score.</p>
          </section>
        </div>
      </div>
    </div>
  );
}
