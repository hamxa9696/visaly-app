import { Check, FileUp, FolderUp, Sparkles } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, useApi, type Task } from "../api";
import EmailConnect from "../components/EmailConnect";
import { Spinner, useToast } from "../components/ui";
import FormAnswers from "../components/FormAnswers";
import WriterPicker from "../components/WriterPicker";
import { fromDrop, fromInput, send, summary, type Picked } from "../files";

/** First-run setup: the same steps as `ja setup`, for someone who opens Visaly for the first
 * time on a Mac or a Windows PC. Each step is saved as soon as it is done. */

export type SetupStatus = {
  started: boolean; done: boolean; step: string | null; candidate?: string;
  system: "mac" | "windows" | "other"; writers: { codex: boolean; claude: boolean };
  build: {
    state: "idle" | "running" | "done" | "error"; error: string | null;
    stage?: "reading" | "writing" | "retrying" | "checking" | "done" | null; detail?: string | null;
    started?: number | null; now?: number; elapsed?: number | null; writer?: string | null;
  };
  steps?: Record<string, boolean>; answers?: Record<string, any>; consent_text?: string;
  skipped?: boolean; missing?: string[]; knowledge?: "missing" | "unconfirmed" | "confirmed";
  details?: { found: Found; by: string; at?: string };
  salary?: Salary | null;
  fill?: Record<"details" | "salary" | "common", { state: string; error: string | null }>;
  countries?: [string, string][];
  draft?: null | {
    digest: string; name: string; city: string; languages: Record<string, string>; titles: string[];
    roles: { title: string; company: string; start: string; end: string | null; achievements: string[] }[];
    other: string[];
  };
};

export type Found = { city?: string; country?: string; phone?: string; linkedin?: string; nationality?: string;
  languages?: Record<string, string>; role_families?: string[]; notice_period?: string; current_title?: string; years_experience?: number };
export type Salary = { estimates: { country: string; currency: string; low: number; typical: number; high: number }[];
  floor: Record<string, number>; sources: string[]; note: string; by: string; at: string };
const CURRENCY: Record<string, string> = { GB: "GBP", CH: "CHF", CA: "CAD", US: "USD", AU: "AUD", NZ: "NZD", SG: "SGD",
  AE: "AED", SE: "SEK", DK: "DKK", NO: "NOK", PL: "PLN", CZ: "CZK", RO: "RON", JP: "JPY", IN: "INR" };
const currencyOf = (c: string) => CURRENCY[c] ?? "EUR";
const busyJob = (s?: { state: string }) => s?.state === "queued" || s?.state === "running";

const STEPS = [
  { key: "start", label: "You" }, { key: "writer", label: "Writer" }, { key: "documents", label: "Documents" },
  { key: "answers", label: "Goals" }, { key: "form", label: "Form answers" },
  { key: "profile", label: "Profile" }, { key: "knowledge", label: "What Visaly knows" }, { key: "sending", label: "Sending" },
];
const COUNTRIES: [string, string][] = [["GB", "United Kingdom"], ["IE", "Ireland"], ["NL", "Netherlands"],
  ["DE", "Germany"], ["CH", "Switzerland"], ["FR", "France"], ["IT", "Italy"], ["CA", "Canada"], ["FI", "Finland"],
  ["SE", "Sweden"], ["NO", "Norway"], ["DK", "Denmark"], ["LU", "Luxembourg"], ["PT", "Portugal"],
  ["AE", "United Arab Emirates"], ["SA", "Saudi Arabia"], ["QA", "Qatar"], ["KW", "Kuwait"], ["OM", "Oman"], ["BH", "Bahrain"]];
const LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"];
const FAMILIES: [string, string, string][] = [
  ["project_delivery", "Project delivery and coordination", "Project manager, delivery manager, coordinator, operations"],
  ["business_development_sales", "Business development and sales", "Account executive, business development, customer success"],
];

export default function Setup({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const step = status.started ? status.step : "start";
  const at = STEPS.findIndex((s) => s.key === step);
  return (
    <div className="min-h-screen bg-canvas px-4 py-10">
      <div className="mx-auto max-w-2xl">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold">Welcome to Visaly</h1>
            <p className="mt-1 text-sm text-muted">About 10 minutes, once. Each step is saved as you go, so you can stop and come back. Everything you give stays on this computer.</p>
          </div>
          {status.started && <SkipButton reload={reload} />}
        </div>
        <ol className="my-6 flex flex-wrap gap-2 text-xs">
          {STEPS.map((s, i) => (
            <li key={s.key} className={`chip ${i < at ? "bg-emerald-50 text-emerald-700" : i === at ? "bg-teal-600 text-white" : "bg-white text-muted"}`}>
              {i < at && <Check className="mr-1 inline size-3" />}{i + 1}. {s.label}
            </li>
          ))}
        </ol>
        <div className="card p-6">
          {step === "start" && <Start reload={reload} />}
          {step === "documents" && <Documents reload={reload} />}
          {step === "answers" && <Answers status={status} reload={reload} />}
          {step === "form" && <FormStep reload={reload} />}
          {step === "writer" && <Writer status={status} reload={reload} />}
          {step === "profile" && <ProfileStep status={status} reload={reload} />}
          {step === "knowledge" && <KnowledgeStep status={status} reload={reload} />}
          {step === "sending" && <Sending status={status} reload={reload} />}
        </div>
      </div>
    </div>
  );
}

/** Look around first: search jobs now, finish set-up before applying. */
function SkipButton({ reload }: { reload: () => void }) {
  const toast = useToast();
  return (
    <button className="btn btn-ghost h-9 text-sm" title="Search and look at jobs now. Visaly prepares and sends applications once set-up is finished."
      onClick={async () => { try { await api("/setup/skip", {}); reload(); } catch (e) { toast((e as Error).message, "error"); } }}>
      Skip for now: look at jobs first
    </button>
  );
}

/** One question. A single box is a <label>; a group of buttons or boxes is a <fieldset>, so a
 * click on one never also clicks the first (the "pick at least one" bug of the goals step). */
function Field({ label, hint, children, group = false }: { label: string; hint?: string; children: ReactNode; group?: boolean }) {
  const head = <><span className="font-medium">{label}</span>{hint && <span className="block text-xs text-muted">{hint}</span>}</>;
  return group
    ? <fieldset className="mb-4 block text-sm"><legend className="contents">{head}</legend><div className="mt-1">{children}</div></fieldset>
    : <label className="mb-4 block text-sm">{head}<div className="mt-1">{children}</div></label>;
}
const input = "w-full rounded-xl border border-line bg-white px-3 py-2 text-sm";

function useSave(reload: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const save = async (path: string, body: unknown) => {
    setBusy(true);
    try { await api(path, body); reload(); } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };
  return { busy, save };
}

function Start({ reload }: { reload: () => void }) {
  const [name, setName] = useState(""); const [email, setEmail] = useState("");
  const { busy, save } = useSave(reload);
  return (
    <>
      <h2 className="mb-4 text-lg font-semibold">Who are you?</h2>
      <Field label="Full name, as on your CV"><input className={input} value={name} onChange={(e) => setName(e.target.value)} /></Field>
      <Field label="Email address you apply with" hint="Employers answer here. Visaly never asks for its password.">
        <input className={input} type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
      <button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/start", { name, email })}>{busy ? "Saving…" : "Continue"}</button>
    </>
  );
}

type Doc = { name: string; kind: string; label: string; readable: boolean };
/** The groups documents are sorted into, in the order a candidate gathers them. */
const GROUPS: { kind: string; title: string; why: string; needed?: boolean }[] = [
  { kind: "cv", title: "Your CV", why: "Needed. Your roles, dates and results: every CV Visaly writes starts from it.", needed: true },
  { kind: "letter", title: "Cover letters you wrote", why: "Optional. Visaly learns how you write and what you like to say." },
  { kind: "certificate", title: "Certificates and courses", why: "Optional. Listed on your CV and uploaded where a form asks for them." },
  { kind: "degree", title: "Degrees and transcripts", why: "Optional. Your qualifications, for forms that ask for them." },
  { kind: "other", title: "Anything else", why: "Optional. References, your LinkedIn profile as PDF, notes about projects or results." },
];
const KIND_NAMES: [string, string][] = [["cv", "CV"], ["letter", "Cover letter"], ["certificate", "Certificate"], ["degree", "Degree"], ["linkedin", "LinkedIn profile"], ["other", "Other"]];

function Documents({ reload }: { reload: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState("");
  const { data, reload: again } = useApi<{ documents: Doc[] }>("/documents");
  const pick = useRef<HTMLInputElement>(null);
  const pickFolder = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const docs = (data?.documents ?? []).filter((d) => d.kind !== "notes");
  const groupOf = (d: Doc) => d.kind === "linkedin" ? "other" : d.kind;
  const hasCv = docs.some((d) => d.kind === "cv");
  async function upload(picked: Picked[]) {
    const sent = await send(picked, setBusy);
    toast(summary(sent), sent.failed.length || sent.warnings.length ? "error" : undefined);
    sent.failed.concat(sent.warnings).slice(0, 3).forEach((line) => toast(line, "error"));
    again();
  }
  async function move(d: Doc, kind: string) {
    try { await api("/documents/kind", { name: d.name, kind }); again(); } catch (e) { toast((e as Error).message, "error"); }
  }
  return (
    <>
      <h2 className="text-lg font-semibold">Your documents</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Give everything at once: your CV, cover letters, certificates, degrees, references. Whole folders work too. Visaly sorts them below; move any file that landed in the wrong place. Every CV and letter Visaly writes uses only facts from these, so the more you give, the less you are asked later. PDF, Word or text; save photos of certificates as PDF first.</p>
      <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={async (e) => { e.preventDefault(); setDrag(false); upload(await fromDrop(e.dataTransfer)); }}
        className={`flex flex-wrap items-center gap-2 rounded-2xl border-2 border-dashed p-4 ${drag ? "border-teal bg-teal-50/60" : "border-line"}`}>
        <button className="btn btn-primary" onClick={() => pick.current?.click()} disabled={!!busy}><FileUp className="size-4" />Upload files</button>
        <button className="btn btn-ghost" onClick={() => pickFolder.current?.click()} disabled={!!busy}><FolderUp className="size-4" />Upload a folder</button>
        <span className="text-sm text-muted">{busy || "or drop files and folders here"}</span>
      </div>
      <input ref={pick} type="file" multiple accept=".pdf,.docx,.txt,.md" className="hidden" onChange={(e) => { upload(fromInput(e.target.files)); e.target.value = ""; }} />
      <input ref={pickFolder} type="file" className="hidden" {...{ webkitdirectory: "", directory: "" }} onChange={(e) => { upload(fromInput(e.target.files)); e.target.value = ""; }} />
      <ul className="mt-5 space-y-3">
        {GROUPS.map((g) => {
          const mine = docs.filter((d) => groupOf(d) === g.kind);
          return (
            <li key={g.kind} className="rounded-xl p-3 ring-1 ring-inset ring-line">
              <div className="flex items-start gap-2">
                {mine.length ? <Check className="mt-0.5 size-4 shrink-0 text-emerald-600" />
                  : <span className={`mt-1.5 size-2 shrink-0 rounded-full ${g.needed ? "bg-amber-500" : "bg-slate-300"}`} />}
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium">{g.title} <span className="font-normal text-muted">{mine.length ? `(${mine.length})` : g.needed ? "still needed" : ""}</span></div>
                  <p className="text-xs text-muted">{g.why}</p>
                  {mine.length > 0 && (
                    <ul className="mt-2 space-y-1">{mine.map((d) => (
                      <li key={d.name} className="flex flex-wrap items-center gap-2 text-sm">
                        <span className="min-w-0 flex-1 truncate" title={d.name}>{d.name}</span>
                        {!d.readable && <span className="text-xs text-amber-700" title="Visaly could not read words in it: a scan or photo. Save it as a text PDF if you can.">no words read</span>}
                        <select aria-label={`Kind of ${d.name}`} className="rounded-lg border border-line bg-white px-2 py-1 text-xs" value={d.kind} onChange={(e) => move(d, e.target.value)}>
                          {KIND_NAMES.map(([k, n]) => <option key={k} value={k}>{n}</option>)}
                        </select>
                      </li>))}</ul>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
      {docs.length > 0 && !hasCv && <p className="mt-3 text-sm text-amber-800">None of these reads as a CV. If your CV is here, set it to "CV"; if not, add it.</p>}
      <div className="mt-5"><button className="btn btn-primary" disabled={!!busy || !hasCv} onClick={reload}>Continue</button></div>
    </>
  );
}

function Answers({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const a = status.answers ?? {};
  const found = status.details?.found ?? {};
  const toast = useToast();
  const reading = busyJob(status.fill?.details);
  const pricing = busyJob(status.fill?.salary);
  const [form, setForm] = useState({
    city: a.city ?? found.city ?? "", phone: a.phone ?? found.phone ?? "", linkedin: a.linkedin ?? found.linkedin ?? "",
    languages: Object.entries(a.languages ?? found.languages ?? { en: "C1" }).map(([code, level]) => ({ code, level: String(level) })),
    target_countries: (a.target_countries ?? []) as string[], target_cities: (a.target_cities ?? []).join(", "),
    role_families: (a.role_families ?? found.role_families ?? []) as string[],
    needs_sponsorship: a.needs_sponsorship?.default ?? true, willing_to_relocate: a.willing_to_relocate ?? true,
    notice_period: a.notice_period ?? found.notice_period ?? "1 month", earliest_start: a.earliest_start ?? "",
    salary: { ...(a.salary_floor ?? {}) } as Record<string, string | number>, accept_privacy_notices: a.accept_privacy_notices ?? true,
    hands_on: true,
  });
  const set = (k: string, v: unknown) => setForm((f) => ({ ...f, [k]: v }));
  const toggle = (k: "target_countries" | "role_families", v: string) =>
    set(k, form[k].includes(v) ? form[k].filter((x) => x !== v) : [...form[k], v]);
  const { busy, save } = useSave(reload);
  const asked = useRef(false);

  // read the CV once, as soon as this step opens (one AI call; code's quick read is already in)
  useEffect(() => {
    if (asked.current || status.details?.by !== "code" || reading || status.fill?.details?.state === "failed") return;
    asked.current = true;
    api("/fill/details", {}).then(reload).catch(() => undefined);
  }, []); // eslint-disable-line
  // while the AI reads or prices, look again every few seconds
  useEffect(() => { if (!reading && !pricing) return; const t = setInterval(reload, 3000); return () => clearInterval(t); }, [reading, pricing, reload]);
  // what the CV says fills the boxes that are still empty
  useEffect(() => {
    setForm((f) => ({
      ...f, city: f.city || found.city || "", phone: f.phone || found.phone || "", linkedin: f.linkedin || found.linkedin || "",
      languages: !a.languages && found.languages && Object.keys(found.languages).length ? Object.entries(found.languages).map(([code, level]) => ({ code, level })) : f.languages,
      role_families: f.role_families.length ? f.role_families : found.role_families ?? [],
      notice_period: a.notice_period ? f.notice_period : found.notice_period || f.notice_period,
    }));
  }, [status.details?.at]); // eslint-disable-line
  // the market estimate fills the salary boxes that are still empty
  useEffect(() => {
    const floor = status.salary?.floor; if (!floor) return;
    setForm((f) => ({ ...f, salary: { ...Object.fromEntries(Object.entries(floor).map(([c, n]) => [c, n])), ...Object.fromEntries(Object.entries(f.salary).filter(([, v]) => String(v).trim())) } }));
  }, [status.salary?.at]); // eslint-disable-line

  const all = status.countries ?? COUNTRIES;
  const main = COUNTRIES.map(([c]) => c);
  const shown = [...main, ...form.target_countries.filter((c) => !main.includes(c))];
  const name = (c: string) => all.find(([k]) => k === c)?.[1] ?? c;
  const currencies = [...new Set([...form.target_countries.map(currencyOf), "USD"])];
  const estimate = async () => {
    if (!form.target_countries.length) { toast("Pick your countries first", "error"); return; }
    try { await api("/fill/salary", { countries: form.target_countries }); reload(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const fromCv = Object.keys(found).length > 0;

  return (
    <>
      <h2 className="text-lg font-semibold">Your goals</h2>
      <p className={`mb-4 mt-1 flex items-center gap-2 text-sm ${reading ? "text-teal-800" : "text-muted"}`}>
        {reading ? <><Spinner className="size-3.5" />Reading your CV to fill in what it already says…</>
          : fromCv ? <><Check className="size-4 text-emerald-600" />Filled in from your CV where it says so. Check each answer and change what is wrong.</>
          : "Answer once; Visaly uses these on every application."}
      </p>
      <Field label="City you live in now"><input className={input} value={form.city} onChange={(e) => set("city", e.target.value)} /></Field>
      <Field label="Phone, with country code" hint="Optional"><input className={input} value={form.phone} onChange={(e) => set("phone", e.target.value)} /></Field>
      <Field label="LinkedIn address" hint="Optional"><input className={input} value={form.linkedin} onChange={(e) => set("linkedin", e.target.value)} /></Field>
      <Field group label="Languages" hint="Two-letter code (en, fr, de, ur…) and level: C2 native, C1 fluent, B2 professional, B1 intermediate, A2 basic">
        {form.languages.map((l, i) => (
          <div key={i} className="mb-2 flex gap-2">
            <input aria-label="Language code" className={`${input} w-24`} maxLength={2} value={l.code} onChange={(e) => set("languages", form.languages.map((x, j) => j === i ? { ...x, code: e.target.value } : x))} />
            <select aria-label="Level" className={`${input} w-28`} value={l.level} onChange={(e) => set("languages", form.languages.map((x, j) => j === i ? { ...x, level: e.target.value } : x))}>
              {LEVELS.map((v) => <option key={v}>{v}</option>)}</select>
            <button type="button" className="btn btn-ghost h-9" onClick={() => set("languages", form.languages.filter((_, j) => j !== i))}>Remove</button>
          </div>))}
        <button type="button" className="btn btn-ghost h-9" onClick={() => set("languages", [...form.languages, { code: "", level: "B2" }])}>Add a language</button>
      </Field>
      <Field group label="Countries you want to work in" hint="Pick as many as you like. Jobs are searched in these countries.">
        <div className="flex flex-wrap gap-2">{shown.map((c) => (
          <button type="button" key={c} aria-pressed={form.target_countries.includes(c)} onClick={() => toggle("target_countries", c)}
            className={`chip h-8 px-3 text-xs ${form.target_countries.includes(c) ? "bg-teal-600 text-white" : "bg-white ring-1 ring-line hover:ring-teal-400"}`}>
            {form.target_countries.includes(c) && <Check className="size-3" />}{name(c)}</button>))}</div>
        <select aria-label="Add another country" className={`${input} mt-2 w-full sm:w-72`} value="" onChange={(e) => { if (e.target.value) set("target_countries", [...new Set([...form.target_countries, e.target.value])]); }}>
          <option value="">Add another country…</option>
          {all.filter(([c]) => !shown.includes(c)).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
        </select>
      </Field>
      <Field label="Preferred cities" hint="Optional, separated by commas"><input className={input} value={form.target_cities} onChange={(e) => set("target_cities", e.target.value)} /></Field>
      <Field group label="The kind of roles you want" hint={found.role_families?.length ? "Ticked from the roles on your CV" : undefined}>
        {FAMILIES.map(([k, label, hint]) => (
          <label key={k} className="mb-2 flex items-start gap-2"><input type="checkbox" className="mt-1" checked={form.role_families.includes(k)} onChange={() => toggle("role_families", k)} />
            <span>{label}<span className="block text-xs text-muted">{hint}</span></span></label>))}
      </Field>
      <label className="mb-4 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={form.hands_on} onChange={(e) => set("hands_on", e.target.checked)} />
        <span>Hands-on jobs too<span className="block text-xs text-muted">Warehouse, hospitality, care, driving, production: work anyone can be trained for, often with a visa route. They come after your own kind of role.</span></span></label>
      <label className="mb-2 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.needs_sponsorship} onChange={(e) => set("needs_sponsorship", e.target.checked)} />I need visa sponsorship to work in these countries</label>
      <label className="mb-4 flex items-center gap-2 text-sm"><input type="checkbox" checked={form.willing_to_relocate} onChange={(e) => set("willing_to_relocate", e.target.checked)} />I am willing to relocate</label>
      <Field label="Notice period"><input className={input} value={form.notice_period} onChange={(e) => set("notice_period", e.target.value)} /></Field>
      <Field label="Earliest start date" hint="Optional"><input className={input} type="date" value={form.earliest_start} onChange={(e) => set("earliest_start", e.target.value)} /></Field>

      <fieldset className="mb-5 rounded-2xl p-4 ring-1 ring-inset ring-line">
        <legend className="px-1 text-sm font-medium">Lowest yearly salary you would accept</legend>
        <p className="text-xs text-muted">One figure per currency, before tax. Visaly can estimate them from current market pay for your roles in your countries.</p>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {currencies.map((c) => (
            <label key={c} className="flex items-center gap-2 text-sm"><span className="w-12 font-medium">{c}</span>
              <input className={input} inputMode="numeric" placeholder={status.salary?.floor?.[c] ? String(status.salary.floor[c]) : "For example: 45000"}
                value={form.salary[c] ?? ""} onChange={(e) => set("salary", { ...form.salary, [c]: e.target.value.replace(/\D/g, "") })} /></label>))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button type="button" className="btn btn-ghost h-9" disabled={pricing} onClick={estimate}>
            {pricing ? <><Spinner className="size-3.5" />Looking up market pay…</> : <><Sparkles className="size-4" />{status.salary ? "Estimate again" : "Estimate from market pay"}</>}</button>
          {status.fill?.salary?.state === "failed" && <span className="text-xs text-rose-700">{status.fill.salary.error}</span>}
        </div>
        {status.salary && !pricing && (
          <div className="mt-3 rounded-xl bg-canvas p-3 text-xs">
            <ul className="space-y-1">{status.salary.estimates.map((s) => (
              <li key={s.country}><b className="font-semibold">{name(s.country)}</b>: typically {s.typical.toLocaleString()} {s.currency} (range {s.low.toLocaleString()} to {s.high.toLocaleString()})</li>))}</ul>
            <p className="mt-1.5 text-muted">{status.salary.note} Sources: {status.salary.sources.join(", ")}.</p>
          </div>
        )}
      </fieldset>
      <label className="mb-5 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={form.accept_privacy_notices} onChange={(e) => set("accept_privacy_notices", e.target.checked)} />Visaly may tick an employer's privacy-notice box for me when a form needs it</label>
      <button className="btn btn-primary" disabled={busy} onClick={() => {
        if (!form.target_countries.length) { toast("Pick at least one country you want to work in.", "error"); return; }
        if (!form.role_families.length) { toast("Tick the kind of roles you want.", "error"); return; }
        save("/setup/answers", { ...form, salary_floor: Object.fromEntries(Object.entries(form.salary).filter(([, v]) => String(v).trim())) });
      }}>{busy ? "Saving…" : "Continue"}</button>
    </>
  );
}

/** The questions forms keep asking, answered once: filled from the documents where they say
 * so. Each answer here is a form that does not stop to ask. */
function FormStep({ reload }: { reload: () => void }) {
  const { busy, save } = useSave(reload);
  return (
    <>
      <h2 className="text-lg font-semibold">Answers forms keep asking</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Answer what you can now: each answer is a question no form will stop to ask you later. Skip any you would rather answer per form; Settings keeps them all.</p>
      <FormAnswers />
      <div className="mt-5"><button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/form", {})}>{busy ? "Saving…" : "Continue"}</button></div>
    </>
  );
}

function Writer({ reload }: { status: SetupStatus; reload: () => void }) {
  return (
    <>
      <h2 className="text-lg font-semibold">Your writer</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Visaly writes with Codex (your ChatGPT plan) or Claude (your Claude plan): no API key, and your computer needs little memory. If one reaches its plan limit, Visaly uses the other, and the writer on this computer is the free backup. Pick one that says Ready; the others show what they need.</p>
      <WriterPicker onPicked={reload} />
    </>
  );
}

const STAGES = [
  ["reading", "Gather your documents"],
  ["writing", "Your writer drafts your profile"],
  ["checking", "Check every claim against your documents"],
] as const;

function clock(seconds: number) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** What the writer is doing while it drafts the profile, and for how long: a person waiting
 * sees the steps and a clock, not only a spinner. */
function BuildProgress({ build }: { build: SetupStatus["build"] }) {
  // the server's clock says how long it has run; this page counts on from there each second
  const [base] = useState(() => ({ at: Date.now(), elapsed: build.started && build.now ? build.now - build.started : 0 }));
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const elapsed = base.elapsed + (now - base.at) / 1000;
  const stage = build.stage === "retrying" ? "writing" : build.stage || "reading";
  const at = STAGES.findIndex(([key]) => key === stage);
  const writer = build.writer === "claude" ? "Claude" : build.writer === "codex" ? "Codex" : "Your writer";
  return (
    <div aria-live="polite">
      <h2 className="text-lg font-semibold">Building your profile</h2>
      <p className="mb-4 mt-1 text-sm text-muted">{writer} reads your documents once and lists your roles and achievements. It usually takes 1 to 4 minutes; you can leave this page and come back.</p>
      <div className="mb-4 flex items-center gap-3 rounded-xl border border-line p-3">
        <Spinner />
        <div className="min-w-0 flex-1 text-sm">{build.detail || "Starting"}</div>
        <div className="font-mono text-sm tabular-nums" title="Time since it started">{clock(elapsed)}</div>
      </div>
      <ol className="space-y-2 text-sm">
        {STAGES.map(([key, label], i) => (
          <li key={key} className={`flex items-center gap-2 ${i > at ? "text-muted" : ""}`}>
            {i < at ? <Check className="size-4 text-emerald-600" /> : i === at ? <span className="size-4 rounded-full border-2 border-current" /> : <span className="size-4 rounded-full border border-line" />}
            <span className={i === at ? "font-medium" : ""}>{label}</span>
            {key === "writing" && build.stage === "retrying" && <span className="chip bg-amber-100 text-amber-800">Correcting the draft</span>}
          </li>
        ))}
      </ol>
      {elapsed > 360 && <p className="mt-4 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">This is taking longer than usual. Long documents or a busy writer can take up to 10 minutes. If nothing changes after that, check that {writer} is still signed in on this computer, then try again.</p>}
    </div>
  );
}

function ProfileStep({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const { busy, save } = useSave(reload);
  const running = status.build.state === "running";
  useEffect(() => { if (!running) return; const t = setInterval(reload, 3000); return () => clearInterval(t); }, [running, reload]);
  const d = status.draft;
  if (running) return <BuildProgress build={status.build} />;
  if (!d) return (
    <>
      <h2 className="text-lg font-semibold">Your profile</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Your writer reads your documents once and lists your roles and achievements. You check it; nothing is claimed that is not in your documents.</p>
      {status.build.state === "error" && <p className="mb-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{status.build.error}</p>}
      <button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/profile", {})}><Sparkles className="size-4" />Build my profile</button>
    </>
  );
  return (
    <>
      <h2 className="text-lg font-semibold">Is this you?</h2>
      <p className="mb-4 mt-1 text-sm text-muted">Every CV and letter is built only from this. If something is wrong or missing, add a document that says it right and build it again.</p>
      <p className="font-medium">{d.name} · {d.city}</p>
      {d.titles.length > 0 && <p className="mt-1 text-sm text-muted">Applying as: {d.titles.join(", ")}</p>}
      <div className="mt-4 space-y-3">{d.roles.map((r, i) => (
        <div key={i} className="rounded-xl bg-canvas p-3 text-sm">
          <div className="font-medium">{r.title} at {r.company} <span className="text-xs text-muted">{r.start} – {r.end ?? "now"}</span></div>
          <ul className="mt-1 list-disc pl-5 text-ink/80">{r.achievements.map((x, j) => <li key={j}>{x}</li>)}</ul>
        </div>))}</div>
      {d.other.length > 0 && <ul className="mt-3 list-disc pl-5 text-sm text-ink/80">{d.other.map((x, i) => <li key={i}>{x}</li>)}</ul>}
      <div className="mt-5 flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/confirm", { digest: d.digest })}>Yes, this is right</button>
        <button className="btn btn-ghost" disabled={busy} onClick={() => save("/setup/profile", {})}>Build it again</button>
      </div>
    </>
  );
}

type Known = {
  built: boolean; confirmed?: boolean; unconfirmed?: number; current_title?: string;
  facts?: Record<string, { text: string }[]>;
  stories?: { situation: string; action: string; result: string }[];
  inferences?: { claim: string; shown_as?: string }[];
  values?: { text: string }[];
};

/** Every CV and letter is written only from what the candidate confirmed here: the facts,
 *  stories and conclusions Visaly drew from their documents. */
function KnowledgeStep({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const toast = useToast();
  const { data: known, reload: again } = useApi<Known>("/knowledge");
  const { data: tasks } = useApi<Task[]>("/tasks", 3000);
  const job = tasks?.find((t) => t.kind === "kb");
  const running = job?.status === "queued" || job?.status === "running";
  const [busy, setBusy] = useState(false);
  const was = useRef(false);
  useEffect(() => { if (was.current && !running) { again(); reload(); } was.current = running; }, [running]); // eslint-disable-line
  const build = async () => { try { await api("/knowledge/rebuild", {}); } catch (e) { toast((e as Error).message, "error"); } };
  // organised automatically once the profile is confirmed; started here if that did not happen
  useEffect(() => { if (known && !known.built && tasks && !job) build(); }, [known?.built, tasks === undefined]); // eslint-disable-line

  if (!known || running || !known.built) return (
    <>
      <h2 className="text-lg font-semibold">What Visaly knows about you</h2>
      <p className="mt-1 text-sm text-muted">Your writer is organising your documents into facts and stories: your results, the problems you solved, what you are good at. It takes a few minutes, once.</p>
      {job?.status === "failed"
        ? <div className="mt-4 rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{job.error}<button className="btn btn-ghost mt-2 h-9" onClick={build}>Try again</button></div>
        : <p className="mt-4 flex items-center gap-2 text-sm text-teal-800"><Spinner className="size-4" />{job?.progress || "Organising your documents…"}</p>}
    </>
  );
  const facts = Object.values(known.facts ?? {}).flat();
  const confirm = async () => {
    setBusy(true);
    try { await api("/knowledge/confirm", {}); reload(); } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };
  return (
    <>
      <h2 className="text-lg font-semibold">Is this what you want employers to know?</h2>
      <p className="mt-1 text-sm text-muted">
        Visaly found {facts.length} facts and {known.stories?.length ?? 0} stories in your documents. Every CV and letter is written only from these, never from anything else.
        You can change any item later on the Documents page.
      </p>
      {!!known.stories?.length && (
        <div className="mt-4">
          <h3 className="text-sm font-semibold">Your stories</h3>
          <ul className="scroll-thin mt-2 max-h-64 space-y-2 overflow-y-auto pr-1">{known.stories.map((s, i) => (
            <li key={i} className="rounded-xl bg-canvas p-3 text-sm"><span className="text-muted">{s.situation}</span> {s.action} <b className="font-medium">{s.result}</b></li>))}</ul>
        </div>)}
      {!!known.inferences?.length && (
        <div className="mt-4">
          <h3 className="text-sm font-semibold">What Visaly concludes about you</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink/85">{known.inferences.slice(0, 8).map((x, i) => <li key={i}>{x.shown_as || x.claim}</li>)}</ul>
        </div>)}
      <div className="mt-5 flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={busy} onClick={confirm}>{busy ? "Saving…" : "Yes, use this"}</button>
        <button className="btn btn-ghost" disabled={busy} onClick={build}>Organise it again</button>
      </div>
      {status.knowledge === "unconfirmed" && known.confirmed === false && known.unconfirmed ? <p className="mt-2 text-xs text-muted">{known.unconfirmed} items are new since you last looked.</p> : null}
    </>
  );
}

function Sending({ status, reload }: { status: SetupStatus; reload: () => void }) {
  const { busy, save } = useSave(reload);
  return (
    <>
      <h2 className="text-lg font-semibold">Sending applications</h2>
      <p className="mb-3 mt-1 text-sm text-muted">Visaly can send applications for you when every check passes, or prepare them for you to look at first. You can change this any time in Settings.</p>
      <div className="mb-5 rounded-2xl bg-white/60 p-4 ring-1 ring-inset ring-black/[.05]">
        <h3 className="mb-1 font-semibold">Connect your email (recommended, 3 minutes)</h3>
        <p className="mb-3 text-sm text-muted">Many employers take applications by email. Connected, each one arrives in your Drafts written, with your CV and cover letter attached, and Visaly reads employers' replies. You can also do this later in Settings.</p>
        <EmailConnect compact />
      </div>
      <blockquote className="mb-4 rounded-xl bg-canvas p-3 text-sm">{status.consent_text}</blockquote>
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={busy} onClick={() => save("/setup/sending", { auto: true })}>I agree: send for me</button>
        <button className="btn btn-ghost" disabled={busy} onClick={() => save("/setup/sending", { auto: false })}>Let me review first</button>
      </div>
    </>
  );
}
