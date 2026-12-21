import { Check, ChevronDown, Search, Sparkles } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, useApi } from "../api";
import { Spinner, useToast } from "./ui";

type Field = { key: string; label: string; type: "number" | "text" | "yesno" | "choice" | "longtext"; hint?: string; options?: string[]; value: any; filled?: boolean };
type Saved = { question: string; value: string; source?: string; asked?: string; evidence?: string | null };
type FillState = { jobs: Record<"details" | "salary" | "common", { state: string; error: string | null }> };
type Data = { fields: Field[]; saved: Saved[] };

/** The standing answers, in the groups a candidate thinks in. A key not listed goes to "Other". */
const GROUPS: { title: string; sub: string; keys: string[] }[] = [
  { title: "Your address", sub: "Most forms ask for it; a form without it stops until you answer.", keys: ["address", "postcode", "country"] },
  { title: "Pay and start date", sub: "Used for salary, notice and start-date questions.",
    keys: ["salary_floor.CAD", "salary_floor.GBP", "salary_floor.EUR", "salary_floor.USD", "notice_period", "earliest_start"] },
  { title: "Visa and right to work", sub: "Used for every sponsorship and right-to-work question.",
    keys: ["nationality", "needs_sponsorship.default", "needs_sponsorship.CA", "needs_sponsorship.GB", "needs_sponsorship.NL", "sponsorship_support", "canada_references"] },
  { title: "How you like to work", sub: "Relocation, office, travel and hours.",
    keys: ["willing_to_relocate", "office_ok", "willing_to_travel", "full_time_ok", "shifts_ok", "driving_licence"] },
  { title: "Background and checks", sub: "Questions about past employers, checks and agreements.",
    keys: ["worked_before", "relatives_at_employers", "non_compete", "background_check_ok", "security_clearance", "interview_adjustments"] },
  { title: "Consent", sub: "Notices and policies forms ask you to accept.", keys: ["accept_privacy_notices", "sign_declarations"] },
];
const empty = (v: unknown) => v === null || v === undefined || v === "";
const clean = (s: Saved) => (s.asked || s.question).replace(/^\*+\s*|\*+\s*$/g, "").trim();

function YesNo({ value, onChange, label }: { value: unknown; onChange: (v: boolean) => void; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-xl bg-canvas p-1 ring-1 ring-inset ring-line">
      {([["Yes", true], ["No", false]] as const).map(([text, v]) => (
        <button type="button" role="radio" aria-checked={value === v} key={text} onClick={() => onChange(v)}
          className={`min-w-16 rounded-lg px-4 py-1.5 text-sm font-semibold transition ${value === v
            ? "bg-white text-teal-800 shadow-sm ring-1 ring-inset ring-teal-500/40" : "text-muted hover:text-ink"}`}>{text}</button>
      ))}
    </div>
  );
}

const OWN = "__own__";

/** A listed answer, or the candidate's own words when none of them fits. */
function Choice({ field, value, onChange }: { field: Field; value: unknown; onChange: (v: string) => void }) {
  const options = field.options ?? [];
  const text = value === null || value === undefined ? "" : String(value);
  const listed = text === "" || options.includes(text);
  const [own, setOwn] = useState(!listed);
  useEffect(() => { if (!listed) setOwn(true); }, [listed]);
  return (
    <div className="flex w-full flex-col gap-2 sm:w-72">
      <select aria-label={field.label} className="input w-full" value={own ? OWN : text}
        onChange={(e) => { if (e.target.value === OWN) { setOwn(true); } else { setOwn(false); onChange(e.target.value); } }}>
        <option value="">Not answered</option>
        {options.map((o) => <option key={o} value={o}>{o}</option>)}
        <option value={OWN}>In my own words…</option>
      </select>
      {own && <input aria-label={`${field.label}, in your own words`} className="input w-full" value={text}
        placeholder="Type your answer" autoFocus={listed} onChange={(e) => onChange(e.target.value)} />}
    </div>
  );
}

/** Answers to the questions forms keep asking. Saved once, used on every application. */
export default function FormAnswers() {
  const { data, setData, reload } = useApi<Data>("/form-answers");
  const { data: fill, reload: reloadFill } = useApi<FillState>("/fill", 4000);
  const filling = Object.values(fill?.jobs ?? {}).some((j) => j.state === "queued" || j.state === "running");
  const wasFilling = useRef(false);
  useEffect(() => { if (wasFilling.current && !filling) reload(); wasFilling.current = filling; }, [filling]); // eslint-disable-line
  const [draft, setDraft] = useState<Record<string, any>>({});
  const [onlyEmpty, setOnlyEmpty] = useState(false);
  const toast = useToast();
  useEffect(() => { if (data) setDraft(Object.fromEntries(data.fields.map((f) => [f.key, f.value ?? ""]))); }, [data]);
  const groups = useMemo(() => {
    if (!data) return [];
    const placed = new Set(GROUPS.flatMap((g) => g.keys));
    const all = [...GROUPS, { title: "Other", sub: "", keys: data.fields.map((f) => f.key).filter((k) => !placed.has(k)) }];
    return all.map((g) => ({ ...g, fields: g.keys.map((k) => data.fields.find((f) => f.key === k)).filter(Boolean) as Field[] }))
      .filter((g) => g.fields.length);
  }, [data]);
  if (!data) return null;

  const missing = data.fields.filter((f) => empty(f.value)).length;
  const done = data.fields.length - missing;
  const changed = data.fields.filter((f) => (f.value ?? "") !== (draft[f.key] ?? "")).length;
  const save = async () => {
    try { setData(await api<Data>("/form-answers", { values: draft })); toast("Answers saved"); }
    catch (e) { toast((e as Error).message, "error"); }
  };

  return (
    <>
      <section id="form-answers" className="card mt-4 p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="max-w-xl">
            <h2 className="text-[17px] font-semibold">Your standing answers</h2>
            <p className="mt-0.5 text-sm text-muted">Application forms keep asking these. Answer once and Visaly uses them on every form. Empty ones are filled from your CV, your goals and market pay for your roles; check them.</p>
            <button disabled={filling} className="btn btn-ghost mt-3 h-9" onClick={async () => {
              try { await api("/fill/details", {}); await api("/fill/salary", {}); await api("/fill/common", {}).catch(() => undefined); reloadFill(); toast("Visaly is reading your documents and market pay"); }
              catch (e) { toast((e as Error).message, "error"); }
            }}>{filling ? <><Spinner className="size-3.5" />Filling from your documents…</> : <><Sparkles className="size-4" />Fill from my documents and market pay</>}</button>
            {Object.values(fill?.jobs ?? {}).filter((j) => j.state === "failed" && j.error).slice(0, 1).map((j) => <p key="e" className="mt-1.5 text-xs text-rose-700">{j.error}</p>)}
          </div>
          <div className="min-w-[200px]">
            <div className="flex items-baseline justify-between text-xs"><span className="font-semibold text-ink">{done} of {data.fields.length} answered</span>
              {missing > 0 && <button onClick={() => setOnlyEmpty((x) => !x)} className="font-semibold text-teal-700 hover:underline">{onlyEmpty ? "Show all" : `Show the ${missing} empty`}</button>}</div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-canvas"><div className="h-full rounded-full bg-teal-500 transition-all" style={{ width: `${(100 * done) / Math.max(1, data.fields.length)}%` }} /></div>
          </div>
        </div>

        <div className="mt-6 space-y-8">
          {groups.map((g) => {
            const fields = onlyEmpty ? g.fields.filter((f) => empty(f.value)) : g.fields;
            if (!fields.length) return null;
            return (
              <fieldset key={g.title}>
                <legend className="text-sm font-semibold">{g.title}</legend>
                {g.sub && <p className="text-xs text-muted">{g.sub}</p>}
                <div className="mt-3 divide-y divide-line rounded-2xl ring-1 ring-inset ring-line">
                  {fields.map((f) => (
                    <div key={f.key} className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
                      <div className="min-w-[220px] flex-1">
                        <div className="flex items-center gap-2 text-sm font-medium">{f.label}
                          {empty(f.value) && <span className="chip bg-amber-50 text-amber-700">Empty</span>}
                          {!empty(f.value) && f.filled && <span className="chip bg-sky-50 text-sky-700" title="Filled from your CV, goals or market pay. Change it if it is wrong.">From your CV and goals</span>}</div>
                        {f.hint && <div className="mt-0.5 text-xs text-faint">{f.hint}</div>}
                      </div>
                      {f.type === "yesno"
                        ? <YesNo label={f.label} value={draft[f.key]} onChange={(v) => setDraft((d) => ({ ...d, [f.key]: v }))} />
                        : f.type === "choice"
                        ? <Choice field={f} value={draft[f.key]} onChange={(v) => setDraft((d) => ({ ...d, [f.key]: v }))} />
                        : f.type === "longtext"
                        ? <textarea aria-label={f.label} className="input min-h-24 w-full py-2 sm:w-96" rows={4}
                            value={draft[f.key] ?? ""} placeholder={f.hint?.replace(/^For example: /, "") ?? ""}
                            onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))} />
                        : <input aria-label={f.label} className="input w-full sm:w-72" type={f.type === "number" ? "number" : "text"} inputMode={f.type === "number" ? "numeric" : undefined}
                            value={draft[f.key] ?? ""} placeholder={f.type === "number" ? "For example: 60000" : f.hint?.replace(/^For example: /, "") ?? ""}
                            onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))} />}
                    </div>
                  ))}
                </div>
              </fieldset>
            );
          })}
        </div>
      </section>

      {changed > 0 && (
        <div className="sticky bottom-20 z-10 mt-4 md:bottom-4 flex items-center justify-between gap-3 rounded-2xl bg-deep px-5 py-3 text-sm text-white shadow-lg">
          <span>{changed === 1 ? "1 answer changed" : `${changed} answers changed`}, not saved yet</span>
          <div className="flex gap-2">
            <button onClick={() => setDraft(Object.fromEntries(data.fields.map((f) => [f.key, f.value ?? ""])))} className="btn h-9 text-teal-50 hover:bg-white/10">Undo</button>
            <button onClick={save} className="btn h-9 bg-white text-deep hover:bg-teal-50"><Check className="size-4" />Save answers</button>
          </div>
        </div>
      )}

      {data.saved.length > 0 && <SavedAnswers saved={data.saved} onSaved={setData} />}
    </>
  );
}

/** Answers given on one form's own question: searchable, a few at a time, each editable. */
function SavedAnswers({ saved, onSaved }: { saved: Saved[]; onSaved: (d: Data) => void }) {
  const [q, setQ] = useState("");
  const [all, setAll] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const toast = useToast();
  const found = saved.filter((s) => !q || `${clean(s)} ${s.value}`.toLowerCase().includes(q.toLowerCase()));
  const shown = all || q ? found : found.slice(0, 8);
  const keep = async (question: string) => {
    try {
      onSaved(await api<Data>("/form-answers", { question, value: edits[question] ?? "" }));
      setEdits((x) => { const y = { ...x }; delete y[question]; return y; });
      toast("Saved");
    } catch (e) { toast((e as Error).message, "error"); }
  };
  return (
    <section className="card mt-4 p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-xl">
          <h2 className="text-[17px] font-semibold">Answers from your forms</h2>
          <p className="mt-0.5 text-sm text-muted">{saved.length} questions one employer asked that you answered. When another form asks the same, Visaly gives the same answer. Change one here and it is used from now on.</p>
        </div>
        <div className="relative w-full sm:w-64">
          <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search questions or answers" aria-label="Search saved answers" className="input pl-9" />
        </div>
      </div>
      <ul className="mt-4 divide-y divide-line">
        {shown.map((s) => (
          <li key={s.question} className="grid gap-2 py-3 sm:grid-cols-[minmax(0,1fr)_18rem] sm:items-center sm:gap-6">
            <div className="min-w-0">
              <p title={clean(s)} className="line-clamp-2 text-sm text-ink/85">{clean(s)}</p>
              {s.source === "documents" && <span title={s.evidence ?? undefined} className="chip mt-1 bg-sky-50 text-sky-700">From your documents</span>}
            </div>
            <div className="flex gap-2">
              <input aria-label={`Answer: ${clean(s)}`} className="input h-9" value={edits[s.question] ?? s.value}
                onChange={(e) => setEdits((x) => ({ ...x, [s.question]: e.target.value }))}
                onKeyDown={(e) => { if (e.key === "Enter" && edits[s.question] !== undefined) keep(s.question); }} />
              {edits[s.question] !== undefined && edits[s.question] !== s.value && <button className="btn btn-primary h-9" onClick={() => keep(s.question)}>Save</button>}
            </div>
          </li>
        ))}
        {!found.length && <li className="py-6 text-center text-sm text-muted">No saved answer matches “{q}”.</li>}
      </ul>
      {!q && found.length > 8 && (
        <button onClick={() => setAll((x) => !x)} className="btn btn-quiet mt-2 h-9">
          <ChevronDown className={`size-4 transition ${all ? "rotate-180" : ""}`} />{all ? "Show fewer" : `Show all ${found.length}`}
        </button>
      )}
    </section>
  );
}
