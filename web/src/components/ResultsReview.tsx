import { BrainCircuit, CheckCircle2, ChevronDown, CircleHelp, RefreshCw, Undo2, XCircle } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, useApi } from "../api";
import { plainError } from "../pages/Activity";
import { Spinner, useToast } from "./ui";

type Collar = "white" | "blue";
type Writer = Collar | "both";
type Change = { type: "writing_rule" | "lead_with" | "stop_role" | "focus_role" | "country_first"; value: string };
type Finding = { title: string; detail: string; kind: "working" | "not_working" | "unclear"; evidence: string[] };
type Suggestion = { id: string; title: string; why: string; change: Change };
type Score = { cv?: number; letter?: number; at?: string } | null;
type Analysis = {
  at: string; writer: string; tier: string; collar?: Collar; verdict: string; confidence: "low" | "medium" | "high";
  score?: number; score_why?: string; writing_score?: Score;
  counts?: { total: Record<string, number>; answered: number };
  findings: Finding[]; suggestions: Suggestion[];
};
type Applied = Change & { id: string; title: string; why: string; at: string; collar?: Writer };
type Job = { kind: string; job: string; often?: string; tier: string; model: string };
type Counts = { total: Record<string, number>; positive: number; answered: number };
type App = { title: string; company: string; country: string; status: string };
type View = {
  collar: Collar; analyses: Analysis[]; applied: Applied[]; counts: Counts; not_ready: string | null;
  sent_by_collar: Record<Collar, number>; writing_score: Score;
  models: { host: string | null; hosts: string[]; jobs: Job[] };
  applications: Record<string, App>;
  task: { status: string; error: string | null; progress: string | null } | null;
};

const when = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
const short = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
const WHAT: Record<Change["type"], string> = {
  writing_rule: "Rule for every CV and letter", lead_with: "CVs and letters lead with",
  stop_role: "Stop applying for", focus_role: "Apply first for", country_first: "Apply first in",
};
const JOBS_KINDS = new Set<Change["type"]>(["stop_role", "focus_role", "country_first"]);
const STATUS: Record<string, string> = {
  interview: "Interview", assessment: "Test", offer: "Offer", rejected: "Rejected",
  acknowledged: "Acknowledged", silent: "No answer", waiting: "Sent recently",
};
const KIND = {
  working: { icon: CheckCircle2, tone: "text-emerald-600", label: "Working" },
  not_working: { icon: XCircle, tone: "text-rose-600", label: "Not working" },
  unclear: { icon: CircleHelp, tone: "text-amber-600", label: "Unclear" },
};
const HOST: Record<string, string> = { claude: "Claude", codex: "Codex" };
const COLLAR: Record<Collar, { label: string; hint: string }> = {
  white: { label: "White collar", hint: "Your own roles: office and professional jobs" },
  blue: { label: "Blue collar", hint: "Hands-on work: warehouse, food, farm, trades" },
};
const WRITER: Record<Writer, string> = { white: "the white-collar writer", blue: "the blue-collar writer", both: "both writers" };
const SURE: Record<string, string> = { low: "Low", medium: "Medium", high: "High" };

function Fold({ title, sub, open = false, children, className = "" }: { title: ReactNode; sub?: ReactNode; open?: boolean; children: ReactNode; className?: string }) {
  return (
    <details open={open} className={`group card ${className}`}>
      <summary className="flex cursor-pointer list-none items-start justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
        <div className="min-w-0"><div className="font-semibold">{title}</div>{sub && <div className="mt-0.5 text-xs text-muted">{sub}</div>}</div>
        <ChevronDown className="mt-0.5 size-5 shrink-0 text-muted transition-transform group-open:rotate-180" aria-hidden />
      </summary>
      <div className="px-5 pb-5">{children}</div>
    </details>
  );
}

function ScoreBox({ label, n, note }: { label: string; n?: number; note?: string }) {
  if (typeof n !== "number") return null;
  const tone = n >= 8 ? "text-emerald-700" : n >= 6 ? "text-amber-700" : "text-rose-700";
  return (
    <div className="rounded-2xl bg-canvas px-4 py-3 ring-1 ring-inset ring-line">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={`text-[26px] font-semibold leading-tight tabular-nums ${tone}`}>{n}<span className="text-sm text-faint">/10</span></div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full bg-teal-600" style={{ width: `${n * 10}%` }} /></div>
      {note && <p className="mt-1.5 text-xs leading-snug text-muted">{note}</p>}
    </div>
  );
}

function Evidence({ ids, apps }: { ids: string[]; apps: Record<string, App> }) {
  const [open, setOpen] = useState(false);
  const known = ids.filter((id) => apps[id]);
  if (!known.length) return null;
  return (
    <div className="mt-1.5 text-xs">
      <button onClick={() => setOpen(!open)} className="text-teal-700 hover:underline">
        {open ? "Hide" : "Based on"} {known.length} {known.length === 1 ? "application" : "applications"}
      </button>
      {open && <ul className="mt-1.5 space-y-1 border-l-2 border-teal/30 pl-3 text-muted">{known.map((id) => (
        <li key={id}>{apps[id].title}, {apps[id].company} ({apps[id].country}): <b className="font-medium">{STATUS[apps[id].status] ?? apps[id].status}</b></li>
      ))}</ul>}
    </div>
  );
}

function Results({ counts, collar }: { counts: Counts; collar: Collar }) {
  const t = counts.total;
  const parts: [string, number, string][] = [
    ["Waiting, sent recently", t.waiting ?? 0, "#cbd5d8"], ["Acknowledged", t.acknowledged ?? 0, "#14b8a6"],
    ["Interviews or tests", counts.positive, "#2563eb"], ["No answer, 14+ days", t.silent ?? 0, "#f59e0b"],
    ["Rejected", t.rejected ?? 0, "#e11d48"],
  ];
  return (
    <section className="card p-5" aria-label="Results so far">
      <div className="flex items-baseline justify-between gap-2"><h3 className="font-semibold">Results so far</h3><span className="text-xs text-muted">{COLLAR[collar].label}</span></div>
      {!!t.sent && <div className="mt-3 flex h-2.5 gap-0.5 overflow-hidden rounded-full" aria-hidden>{parts.filter((p) => p[1]).map(([k, n, c]) => <div key={k} style={{ flex: n, background: c }} />)}</div>}
      <div className="mt-3 grid grid-cols-2 gap-2">
        <div className="rounded-xl bg-canvas px-3 py-2"><div className="text-xl font-semibold tabular-nums">{t.sent ?? 0}</div><div className="text-xs text-muted">Sent</div></div>
        {parts.map(([k, n, c]) => (
          <div key={k} className="rounded-xl bg-canvas px-3 py-2">
            <div className="flex items-center gap-1.5 text-xl font-semibold tabular-nums"><span className="size-2 rounded-full" style={{ background: c }} aria-hidden />{n}</div>
            <div className="text-xs text-muted">{k}</div>
          </div>))}
      </div>
    </section>
  );
}

/** The Strategy page's analysis of what sent applications got back, for white-collar and
 *  blue-collar work apart: results, every analysis (newest first, beside the one picked), its
 *  scores, findings and suggestions, the strategy the ticked suggestions make, and which writer
 *  the candidate implements them for. */
export default function ResultsReview({ onApplied, strategySummary }: { onApplied?: () => void; strategySummary?: string }) {
  const [collar, setCollar] = useState<Collar>("white");
  const { data, setData, reload } = useApi<View>(`/strategy/results?collar=${collar}`, 5000);
  const toast = useToast();
  const [pickedAt, setPickedAt] = useState<string | null>(null);
  const [chosen, setChosen] = useState<Set<string> | null>(null);
  const [writer, setWriter] = useState<Writer | null>(null);
  const [host, setHost] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const running = data?.task?.status === "queued" || data?.task?.status === "running";
  const was = useRef(false);
  useEffect(() => { if (was.current && !running) { reload(); setChosen(null); setPickedAt(null); } was.current = running; }, [running]); // eslint-disable-line
  useEffect(() => { setPickedAt(null); setChosen(null); setWriter(null); }, [collar]);
  if (!data || data.collar !== collar) return <div className="card p-6"><Spinner /></div>;

  const list = data.analyses;
  const latest = list[0];
  const shown = list.find((a) => a.at === pickedAt) ?? latest;
  const isLatest = !!shown && shown === latest;
  const inForce = new Set(data.applied.map((a) => a.id));
  const open = (latest?.suggestions ?? []).filter((s) => !inForce.has(s.id));
  const picked = chosen ?? new Set(open.map((s) => s.id));
  const forWriter = writer ?? collar;
  const reviewer = data.models.jobs.find((j) => j.kind === "results_review");
  const ticked = (latest?.suggestions ?? []).filter((s) => inForce.has(s.id) || picked.has(s.id));

  const start = async () => {
    try {
      await api("/strategy/results", { collar, ...(host ? { host } : {}) }); reload();
      toast(`Analysing your ${COLLAR[collar].label.toLowerCase()} results with ${reviewer?.model ?? "the best model"}: one call, a few minutes.`);
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const implement = async () => {
    setBusy(true);
    try {
      const out = await api<View & { rebuilding: string | null }>("/strategy/results/apply", { ids: [...picked], collar, writer: forWriter });
      setData(out); setChosen(null); onApplied?.();
      toast(`Implemented for ${WRITER[forWriter]}.${out.rebuilding ? " Your strategy is being built again with them." : ""}`);
    } catch (e) { toast((e as Error).message, "error"); }
    setBusy(false);
  };
  const undo = async (id: string) => {
    try { setData(await api<View>("/strategy/results/undo", { id, collar })); } catch (e) { toast((e as Error).message, "error"); }
  };
  const flip = (id: string) => { const next = new Set(picked); if (next.has(id)) next.delete(id); else next.add(id); setChosen(next); };
  const pendingCount = [...picked].filter((id) => !inForce.has(id)).length;
  const ws = shown?.writing_score ?? (isLatest ? data.writing_score : null);

  return (
    <section className="mb-8">
      <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Kind of work">
        {(["white", "blue"] as Collar[]).map((c) => (
          <button key={c} onClick={() => setCollar(c)} aria-pressed={collar === c}
            className={`min-w-[240px] flex-1 rounded-2xl border-2 px-4 py-3 text-left transition-colors ${collar === c ? "border-teal-600 bg-teal-50/40" : "border-line bg-white hover:border-teal/40"}`}>
            <span className="flex items-center justify-between gap-2"><b className="font-semibold">{COLLAR[c].label}</b><span className="text-xs text-muted">{data.sent_by_collar[c]} sent</span></span>
            <span className="block text-xs text-muted">{COLLAR[c].hint}</span>
          </button>))}
      </div>

      <div className="grid gap-5 lg:grid-cols-[300px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Results counts={data.counts} collar={collar} />
          <section className="card p-5" aria-label="Analyses">
            <h3 className="font-semibold">Analyses</h3>
            <p className="text-xs text-muted">Newest first</p>
            {list.length === 0 ? <p className="mt-3 text-sm text-muted">None yet.</p> : (
              <ul className="mt-3 space-y-2">{list.map((a, i) => {
                const on = a === shown;
                return (
                  <li key={a.at}><button onClick={() => setPickedAt(a.at)} aria-pressed={on}
                    className={`w-full rounded-xl border px-3 py-2.5 text-left transition-colors ${on ? "border-2 border-teal-600 bg-teal-50/40" : "border-line bg-white hover:border-teal/40"}`}>
                    <span className="flex items-center gap-1.5 text-xs text-muted">
                      {i === 0 && <span className="chip bg-teal-50 text-teal-800">Latest</span>}{short(a.at)}
                      {typeof a.score === "number" && <span className="ml-auto font-semibold text-ink">{a.score}/10</span>}
                    </span>
                    <span className="mt-1 line-clamp-2 text-sm font-medium leading-snug">{a.verdict}</span>
                  </button></li>);
              })}</ul>)}
          </section>
          {data.models.jobs.length > 0 && (
            <Fold title="Which AI does what" sub="The strongest model analyses and plans; a faster one writes CVs and letters by the dozen.">
              <ul className="space-y-2 text-sm">{data.models.jobs.map((j) => (
                <li key={j.job} className="rounded-xl bg-canvas px-3 py-2 ring-1 ring-inset ring-line">
                  <span className="block">{j.job}</span>
                  <span className="flex justify-between gap-2 text-xs"><b className="font-medium">{j.model}</b><span className="text-muted">{j.often}</span></span>
                </li>))}</ul>
            </Fold>
          )}
        </div>

        <div className="min-w-0 space-y-4">
          {running && <div className="card flex items-center gap-2 p-4 text-sm text-teal-800"><Spinner />{data.task?.progress || "Analysing your results…"}</div>}
          {data.task?.status === "failed" && !running && <p className="rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{plainError(data.task.error)}</p>}

          {!shown ? (
            <div className="card p-8 text-center">
              <BrainCircuit className="mx-auto size-8 text-teal" aria-hidden />
              <h3 className="mt-2 text-lg font-semibold">No {COLLAR[collar].label.toLowerCase()} analysis yet</h3>
              <p className="mx-auto mt-1 max-w-md text-sm text-muted">{data.not_ready ?? "There are enough results to analyse."}</p>
              <button className="btn btn-primary mt-4" disabled={running || !!data.not_ready} onClick={start}><RefreshCw className="size-4" />Analyse my results</button>
            </div>
          ) : (
            <article className={`card p-5 ${isLatest ? "ring-2 ring-teal-600" : ""}`}>
              <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                <span className={`chip ${isLatest ? "bg-teal-50 text-teal-800" : "bg-canvas text-muted"}`}>{isLatest ? "Latest analysis" : "Earlier analysis"}</span>
                {when(shown.at)}, by {HOST[shown.writer] ?? shown.writer}{shown.tier === "top" ? ", best model" : ""}
              </div>
              <p className="mt-2 text-[17px] font-semibold leading-snug">{shown.verdict}</p>
              <p className="mt-1 text-xs text-muted">Certainty: <b className="font-medium">{SURE[shown.confidence] ?? shown.confidence}</b>{shown.confidence === "low" && ", as few employers have answered yet"}.</p>

              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <ScoreBox label="Search set-up" n={shown.score} note={shown.score_why} />
                <ScoreBox label="CVs" n={ws?.cv} note={ws?.at ? `CV review, ${short(ws.at)}` : undefined} />
                <ScoreBox label="Cover letters" n={ws?.letter} note={ws?.at ? `CV review, ${short(ws.at)}` : undefined} />
              </div>

              <h4 className="mt-6 font-semibold">What the AI found</h4>
              <ul className="mt-2 space-y-3">{shown.findings.map((f, i) => {
                const k = KIND[f.kind] ?? KIND.unclear; const Icon = k.icon;
                return (
                  <li key={i} className="flex gap-2.5 rounded-xl bg-canvas p-3">
                    <Icon className={`mt-0.5 size-4 shrink-0 ${k.tone}`} aria-label={k.label} />
                    <div className="text-sm"><b className="font-medium">{f.title}</b><p className="mt-0.5 text-muted">{f.detail}</p>
                      <Evidence ids={f.evidence} apps={data.applications} /></div>
                  </li>);
              })}</ul>

              <div className="mt-6 flex flex-wrap items-baseline justify-between gap-2">
                <h4 className="font-semibold">What to improve</h4>
                {isLatest && open.length > 0 && <span className="text-xs text-muted">Tick the ones to put in your strategy</span>}
              </div>
              <ul className="mt-2 space-y-2">{shown.suggestions.map((s) => {
                const applied = data.applied.find((a) => a.id === s.id);
                const on = !!applied || (isLatest && picked.has(s.id));
                return (
                  <li key={s.id}>
                    <label className={`flex items-start gap-3 rounded-xl border p-3 text-sm ${on ? "border-teal-600/60 bg-teal-50/30" : "border-line"} ${isLatest && !applied ? "cursor-pointer" : ""}`}>
                      <input type="checkbox" className="mt-0.5 size-4 accent-teal-600" checked={on} disabled={!isLatest || !!applied} onChange={() => flip(s.id)} />
                      <span className="min-w-0">
                        <span className="flex flex-wrap items-center gap-1.5"><b className="font-medium">{s.title}</b>
                          <span className={`chip ${JOBS_KINDS.has(s.change.type) ? "bg-sky-50 text-sky-800" : "bg-violet-50 text-violet-800"}`}>{JOBS_KINDS.has(s.change.type) ? "Which jobs" : "How it is written"}</span>
                          {applied && <span className="chip bg-emerald-50 text-emerald-800">In force for {WRITER[applied.collar ?? "both"].replace("the ", "")}</span>}</span>
                        <span className="mt-0.5 block text-xs text-teal-800">{WHAT[s.change.type]}: {s.change.value}</span>
                        <span className="mt-0.5 block text-muted">{s.why}</span>
                      </span>
                    </label>
                  </li>);
              })}</ul>

              {isLatest && (
                <>
                  <details open className="group mt-5 rounded-xl bg-canvas ring-1 ring-inset ring-line">
                    <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 [&::-webkit-details-marker]:hidden">
                      <span><b className="font-semibold">The strategy these changes make</b><span className="block text-xs text-muted">Updates as you tick and untick</span></span>
                      <ChevronDown className="size-5 shrink-0 text-muted transition-transform group-open:rotate-180" aria-hidden />
                    </summary>
                    <div className="space-y-3 px-4 pb-4 text-sm">
                      {strategySummary && <p className="leading-relaxed">{strategySummary}</p>}
                      <div className="grid gap-4 sm:grid-cols-2">
                        {[["Which jobs Visaly picks", true], ["How CVs and letters are written", false]].map(([label, jobs]) => {
                          const xs = ticked.filter((s) => JOBS_KINDS.has(s.change.type) === jobs);
                          return (
                            <div key={String(label)}>
                              <p className="text-xs font-semibold text-muted">{label}</p>
                              {xs.length ? <ul className="mt-1 list-disc space-y-1 pl-4">{xs.map((s) => <li key={s.id}>{WHAT[s.change.type]}: {s.change.value}</li>)}</ul>
                                : <p className="mt-1 text-muted">No change.</p>}
                            </div>);
                        })}
                      </div>
                      <p className="text-xs text-muted">Changes never add a claim that is not in your documents.</p>
                    </div>
                  </details>

                  <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <button className="btn btn-primary" disabled={busy || pendingCount === 0} onClick={implement}>
                        {busy ? <Spinner className="size-4 text-white" /> : <CheckCircle2 className="size-4" />}Implement {pendingCount} {pendingCount === 1 ? "change" : "changes"}
                      </button>
                      <label className="flex items-center gap-2 text-sm text-muted">for
                        <select className="input w-auto py-2 text-sm" value={forWriter} onChange={(e) => setWriter(e.target.value as Writer)} aria-label="Which writer gets these changes">
                          <option value="white">the white-collar writer</option><option value="blue">the blue-collar writer</option><option value="both">both writers</option>
                        </select></label>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {data.models.hosts.length > 1 && !running && !data.not_ready && (
                        <select className="input w-auto py-2 text-sm" value={host || data.models.host || ""} onChange={(e) => setHost(e.target.value)} aria-label="Model for the analysis">
                          {data.models.hosts.map((h) => <option key={h} value={h}>{HOST[h] ?? h} (best model)</option>)}
                        </select>)}
                      <button className="btn btn-ghost" disabled={running || !!data.not_ready} onClick={start}><RefreshCw className="size-4" />Run the analysis again</button>
                    </div>
                    {data.not_ready && <p className="w-full text-xs text-muted">{data.not_ready}</p>}
                  </div>
                </>
              )}
            </article>
          )}

          {data.applied.length > 0 && (
            <Fold title={`Changes in force for the ${COLLAR[collar].label.toLowerCase()} writer`} sub={`${data.applied.length} used for every batch and every CV and letter`}>
              <ul className="divide-y divide-line">{data.applied.map((a) => (
                <li key={a.id} className="flex items-start justify-between gap-3 py-2.5 text-sm">
                  <span><span className="text-xs text-muted">{WHAT[a.type]}:</span> <b className="font-medium">{a.value}</b>
                    <span className="block text-xs text-faint">Applied {short(a.at)} for {WRITER[a.collar ?? "both"]}. {a.why}</span></span>
                  <button className="btn btn-ghost shrink-0 px-2 py-1 text-xs" onClick={() => undo(a.id)}><Undo2 className="size-3.5" />Undo</button>
                </li>))}</ul>
            </Fold>
          )}
        </div>
      </div>
    </section>
  );
}


