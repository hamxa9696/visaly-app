import { ChevronDown, Send } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { api, useApi } from "../api";
import { useRun } from "../run";
import { BorderBeam } from "./magic";
import StartRun from "./StartRun";
import { flag, useToast } from "./ui";

type BatchJob = { id: string; title: string; company: string; country: string; collar: string | null; sendable: boolean; chance: number; size?: string; lane: string; close?: number; matched?: number };
type Batch = { number: number; jobs: BatchJob[]; countries: { country: string; name: string; n: number }[]; auto: number; own_roles: number; top: number; low: number };
type Place = { code: string; name: string; n: number; part_of: string | null };
type Plan = { size: number; per_company: number; done: number; jobs: number; batches: Batch[]; left_out?: { why: string; n: number }[]; place?: string | null; places?: Place[]; collar?: string | null; routes?: string };
type Collar = "" | "white" | "blue";
type Routes = "first" | "only";

/** One choice of a few, as a row of buttons. */
function Choice<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap items-center gap-1.5">
      <span className="mr-1 text-xs font-medium text-muted">{label}</span>
      {options.map(([v, text]) => (
        <button key={v} role="radio" aria-checked={value === v} onClick={() => onChange(v)}
          className={`h-8 rounded-full px-3 text-[12.5px] font-medium ring-1 ring-inset transition ${value === v ? "bg-deep text-white ring-deep" : "bg-white text-ink/75 ring-line hover:bg-teal-50"}`}>{text}</button>
      ))}
    </div>
  );
}

const SIZES = [5, 10, 15, 20, 30];

/** Every found job, best chance first, cut into batches. One batch is applied to at a time. */
export default function Batches({ onStarted }: { onStarted: () => void }) {
  const toast = useToast();
  const [size, setSize] = useState(0);
  const [perCompany, setPerCompany] = useState(0);
  // the batches you want: some countries (or parts of one, such as Scotland), one kind of
  // work, and whether jobs with no visa route on record may come after those with one
  const [chosen, setChosen] = useState<string[]>([]);
  const [collar, setCollar] = useState<Collar>("");
  const [routes, setRoutes] = useState<Routes>("first");
  const place = chosen.join(",");
  const { data, loading } = useApi<Plan>(`/batches?size=${size}&per_company=${perCompany}&place=${encodeURIComponent(place)}&collar=${collar}&routes=${routes}`, 60000);
  const { data: runState } = useRun(8000);
  const [open, setOpen] = useState<number | null>(null);
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [consent, setConsent] = useState(false);
  const { hash } = useLocation();
  // "Apply to the next batch" links here as /jobs#batches; the router does not scroll to a
  // hash, and the batches arrive after the page, so the button seemed to do nothing
  useEffect(() => {
    if (hash === "#batches" && data) document.getElementById("batches")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [hash, !!data]); // eslint-disable-line

  if (!data) return loading ? <div className="card mb-9 h-40 animate-pulse" /> : null;
  const toggle = (code: string) => setChosen((now) => now.includes(code) ? now.filter((c) => c !== code) : [...now, code]);
  const narrowed = chosen.length > 0 || collar !== "" || routes !== "first";
  const builder = (
    <div className="card mb-4 space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Countries">
        <span className="mr-1 text-xs font-medium text-muted">Countries</span>
        <button onClick={() => setChosen([])} aria-pressed={!chosen.length}
          className={`h-8 rounded-full px-3 text-[12.5px] font-medium ring-1 ring-inset transition ${!chosen.length ? "bg-deep text-white ring-deep" : "bg-white text-ink/75 ring-line hover:bg-teal-50"}`}>All</button>
        {(data.places ?? []).map((p) => (
          <button key={p.code} onClick={() => toggle(p.code)} aria-pressed={chosen.includes(p.code)}
            className={`inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-[12.5px] font-medium ring-1 ring-inset transition ${chosen.includes(p.code) ? "bg-deep text-white ring-deep" : "bg-white text-ink/75 ring-line hover:bg-teal-50"}`}>
            <span aria-hidden>{flag(p.part_of ?? p.code)}</span>{p.name}<span className="tabular-nums opacity-70">{p.n}</span>
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <Choice label="Work" value={collar} onChange={setCollar}
          options={[["", "Both"], ["white", "Your roles (white collar)"], ["blue", "Hands-on (blue collar)"]]} />
        <Choice label="Visa" value={routes} onChange={setRoutes}
          options={[["first", "Visa routes first, then the rest"], ["only", "Visa routes only"]]} />
      </div>
    </div>
  );
  if (!data.batches.length) return (
    <section id="batches" className="mb-9 scroll-mt-6">
      {builder}
      <div className="card p-5 text-sm">
      <h2 className="text-base font-semibold">No batch to apply to {narrowed ? "with these choices" : "right now"}</h2>
      {narrowed && <button onClick={() => { setChosen([]); setCollar(""); setRoutes("first"); }} className="btn btn-ghost mt-2 h-9 px-3">Show every job</button>}
      <p className="mt-1 text-muted">
        Every job found so far has been applied to, is waiting for you, or is not one a CV can honestly be written for.
        New jobs are searched every day; you can also search now from the top of this page.
      </p>
      {!!data.left_out?.length && (
        <ul className="mt-3 space-y-1">{data.left_out.slice(0, 4).map((l) => (
          <li key={l.why} className="flex gap-2"><span className="tabular-nums font-medium">{l.n}</span><span className="text-muted first-letter:uppercase">{l.why}</span></li>))}</ul>
      )}
      </div>
    </section>
  );

  async function start(batch: Batch) {
    if (runState && !runState.consented) { setConsent(true); return; }
    setBusy(true);
    try {
      await api("/batches/start", { ids: batch.jobs.map((j) => j.id), size: data!.size, per_company: data!.per_company, place, collar, routes });
      toast(`Batch ${batch.number} started`);
      onStarted();
      document.getElementById("progress")?.scrollIntoView({ behavior: "smooth" });
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  }

  const shown = all ? data.batches : data.batches.slice(0, 4);
  return (
    <section id="batches" className="mb-9 scroll-mt-6">
      {builder}
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-[-0.01em]">{data.jobs.toLocaleString()} jobs in {data.batches.length} {data.batches.length === 1 ? "batch" : "batches"}</h2>
          <p className="text-sm text-muted">Jobs with a visa route first{routes === "only" ? "" : ", then those with none on record"}; within them, closest to your CV first. Apply to one batch at a time{data.done ? `; ${data.done} ${data.done === 1 ? "batch" : "batches"} done so far` : ""}.</p>
          {!!data.left_out?.length && (
            <p className="mt-1 text-xs text-faint">{data.left_out.reduce((sum, x) => sum + x.n, 0)} jobs left out: {data.left_out.map((x) => `${x.n} where ${x.why}`).join("; ")}.</p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="flex items-center gap-2 text-muted">Jobs per batch
            <select className="input h-9 w-[72px] px-2" value={data.size} onChange={(e) => setSize(Number(e.target.value))}>
              {[...new Set([...SIZES, data.size])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-2 text-muted">Per company
            <select className="input h-9 w-[64px] px-2" value={data.per_company} onChange={(e) => setPerCompany(Number(e.target.value))}>
              {[1, 2, 3, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
        </div>
      </div>
      <ol className="space-y-3">
        {shown.map((b, i) => {
          const first = i === 0;
          const needs = b.jobs.length - b.auto;
          return (
            <li key={b.number} className={`card relative overflow-hidden ${first ? "p-5" : "p-4"}`}>
              {first && <BorderBeam size={120} duration={10} />}
              <div className="relative flex flex-wrap items-center gap-x-5 gap-y-3">
                <div className={`grid shrink-0 place-items-center rounded-2xl font-semibold ${first ? "size-14 bg-deep text-lg text-white" : "size-11 bg-teal-900/[.06] text-ink/70"}`} aria-hidden>{b.number}</div>
                <div className="min-w-[220px] flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-semibold">Batch {b.number}</h3>
                    <span className="text-sm text-muted">{b.jobs.length} jobs</span>
                    {first && <span className="chip bg-emerald-50 text-emerald-700">Highest priority</span>}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-ink/75">
                    {b.countries.map((c) => <span key={c.country} title={`${c.name}: ${c.n} jobs`} className="inline-flex items-center gap-1 text-[14px]">{flag(c.country, true)}<span className="tabular-nums">{c.n}</span></span>)}
                  </div>
                  <div className="mt-1 text-xs text-muted">
                    {b.own_roles === b.jobs.length ? "All in your roles" : `${b.own_roles} in your roles, ${b.jobs.length - b.own_roles} open to anyone`}
                    {" · "}{b.auto ? `${b.auto} Visaly can submit itself, ${needs} will likely need your click` : "these forms will likely need your click to submit"}
                  </div>
                </div>
                <button onClick={() => setOpen(open === b.number ? null : b.number)} className="btn btn-ghost h-10" aria-expanded={open === b.number}>
                  {open === b.number ? "Hide jobs" : "See jobs"}<ChevronDown className={`size-4 transition-transform ${open === b.number ? "rotate-180" : ""}`} />
                </button>
                <button onClick={() => start(b)} disabled={busy} className={`btn h-10 ${first ? "btn-primary px-5" : "btn-ghost"}`}><Send className="size-4" />{first ? `Apply to batch ${b.number}` : "Apply to this batch"}</button>
              </div>
              {open === b.number && (
                <ol className="relative mt-4 divide-y divide-line border-t border-line">
                  {b.jobs.map((j, n) => (
                    <li key={j.id} className="flex items-center gap-3 py-2 text-[13px]">
                      <span className="w-5 shrink-0 text-right tabular-nums text-faint">{n + 1}</span>
                      <span aria-hidden>{flag(j.country)}</span>
                      <span className="min-w-0 flex-1 truncate"><b className="font-medium">{j.company}</b> <span className="text-muted">· {j.title}</span></span>
                      {j.lane === "program" && <span className="chip bg-emerald-50 text-emerald-700">Program</span>}
                      {j.lane === "open" && <span className="chip bg-slate-100 text-slate-600" title="Comes after every job with a visa route: the employer is not on a sponsor list and the ad does not offer a visa">No visa route on record</span>}
                      {j.collar === "blue" && <span className="chip bg-amber-50 text-amber-800">Hands-on</span>}
                      {j.close === 2 && <span className="chip bg-teal-50 text-teal-800">Your role</span>}
                      {!!j.matched && <span className="hidden shrink-0 text-xs text-faint md:inline" title="Achievements on your CV that support what this ad asks for">{j.matched} CV matches</span>}
                      <span className="hidden shrink-0 text-xs text-faint sm:inline">{j.sendable ? "Submits itself" : "Your click"}</span>
                    </li>
                  ))}
                </ol>
              )}
            </li>
          );
        })}
      </ol>
      {data.batches.length > 4 && (
        <button onClick={() => setAll((a) => !a)} className="mt-3 text-sm font-semibold text-teal-700 hover:underline">{all ? "Show fewer" : `Show all ${data.batches.length} batches`}</button>
      )}
      {consent && runState && <StartRun status={runState} onClose={() => setConsent(false)} />}
    </section>
  );
}
