import { CheckCircle2, ChevronDown, CircleHelp, Sparkles, XCircle } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, useApi } from "../api";
import { plainError } from "../pages/Activity";
import { Spinner, useToast } from "./ui";
import CurrentStrategy, { type Applied } from "./CurrentStrategy";

type Collar = "white" | "blue";
type Writer = Collar | "both";
type Change = { type: "writing_rule" | "lead_with" | "stop_role" | "focus_role" | "country_first"; value: string };
type Finding = { title: string; detail: string; kind: "working" | "not_working" | "unclear"; evidence: string[] };
type Suggestion = { id: string; title: string; why: string; change: Change };
type Score = { cv?: number; letter?: number; at?: string } | null;
type Analysis = {
  at: string; writer: string; tier: string; collar?: Collar; verdict: string; confidence: "low" | "medium" | "high";
  score?: number; score_why?: string; writing_score?: Score; decided?: boolean;
  findings: Finding[]; suggestions: Suggestion[];
};
type Job = { kind: string; job: string; often?: string; tier: string; model: string };
type App = { title: string; company: string; country: string; status: string };
type View = {
  collar: Collar; analyses: Analysis[]; pending: Analysis | null; timeline: [string, string][];
  applied: Applied[]; not_ready: string | null;
  sent_by_collar: Record<Collar, number>; writing_score: Score;
  models: { host: string | null; hosts: string[]; jobs: Job[] };
  applications: Record<string, App>;
  task: { status: string; error: string | null; progress: string | null } | null;
};

const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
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

/** Scores and findings of one analysis. */
function Body({ a, apps }: { a: Analysis; apps: Record<string, App> }) {
  const ws = a.writing_score;
  return (
    <>
      <p className="text-xs text-muted">By {HOST[a.writer] ?? a.writer}{a.tier === "top" ? ", best model" : ""}. Certainty: <b className="font-medium">{SURE[a.confidence] ?? a.confidence}</b>{a.confidence === "low" && ", as few employers had answered"}.</p>
      {(typeof a.score === "number" || ws) && (
        <div className="mt-3 grid gap-3 sm:grid-cols-3">
          <ScoreBox label="Search set-up" n={a.score} note={a.score_why} />
          <ScoreBox label="CVs" n={ws?.cv} note={ws?.at ? `CV and letter review, ${day(ws.at)}` : undefined} />
          <ScoreBox label="Cover letters" n={ws?.letter} note={ws?.at ? `CV and letter review, ${day(ws.at)}` : undefined} />
        </div>)}
      <h4 className="mt-5 font-semibold">What the AI found</h4>
      <ul className="mt-2 space-y-2">{a.findings.map((f, i) => {
        const k = KIND[f.kind] ?? KIND.unclear; const Icon = k.icon;
        return (
          <li key={i} className="flex gap-2.5 rounded-xl bg-canvas p-3">
            <Icon className={`mt-0.5 size-4 shrink-0 ${k.tone}`} aria-label={k.label} />
            <div className="text-sm"><b className="font-medium">{f.title}</b><p className="mt-0.5 text-muted">{f.detail}</p><Evidence ids={f.evidence} apps={apps} /></div>
          </li>);
      })}</ul>
    </>
  );
}

function Chip({ s }: { s: Suggestion }) {
  const jobs = JOBS_KINDS.has(s.change.type);
  return <span className={`chip ${jobs ? "bg-sky-50 text-sky-800" : "bg-violet-50 text-violet-800"}`}>{jobs ? "Which jobs" : "How it is written"}</span>;
}

function Fold({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children: ReactNode }) {
  return (
    <details className="group card">
      <summary className="flex cursor-pointer list-none items-start justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
        <div className="min-w-0">{title}{sub && <div className="mt-0.5 text-xs text-muted">{sub}</div>}</div>
        <ChevronDown className="mt-0.5 size-5 shrink-0 text-muted transition-transform group-open:rotate-180" aria-hidden />
      </summary>
      <div className="px-5 pb-5">{children}</div>
    </details>
  );
}

/** The Strategy page: for white-collar and blue-collar work apart, the strategy in force (with
 *  the button that runs a new analysis), a new analysis waiting for the candidate to implement
 *  its changes, and the past analyses, folded. */
export default function ResultsReview() {
  const [collar, setCollar] = useState<Collar>("white");
  const { data, setData, reload } = useApi<View>(`/strategy/results?collar=${collar}`, 5000);
  const toast = useToast();
  const [chosen, setChosen] = useState<Set<string> | null>(null);
  const [writer, setWriter] = useState<Writer | null>(null);
  const [host, setHost] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const running = data?.task?.status === "queued" || data?.task?.status === "running";
  const was = useRef(false);
  useEffect(() => { if (was.current && !running) { reload(); setChosen(null); } was.current = running; }, [running]); // eslint-disable-line
  useEffect(() => { setChosen(null); setWriter(null); }, [collar]);
  if (!data || data.collar !== collar) return <div className="card p-6"><Spinner /></div>;

  const fresh = data.pending;
  const picked = chosen ?? new Set((fresh?.suggestions ?? []).map((s) => s.id));
  const forWriter = writer ?? collar;
  const inForce = new Set(data.applied.map((a) => a.id));
  const past = data.analyses.filter((a) => a.at !== fresh?.at);
  const source = data.analyses.find((a) => a.suggestions.some((s) => inForce.has(s.id)));
  const reviewer = data.models.jobs.find((j) => j.kind === "results_review");

  const start = async () => {
    try {
      await api("/strategy/results", { collar, ...(host ? { host } : {}) }); reload();
      toast(`Analysing your ${COLLAR[collar].label.toLowerCase()} results with ${reviewer?.model ?? "the best model"}: a few minutes.`);
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const implement = async () => {
    setBusy(true);
    try {
      setData(await api<View>("/strategy/results/apply", { ids: [...picked], collar, writer: forWriter }));
      setChosen(null); toast(`Implemented for ${WRITER[forWriter]}. It is your current strategy now.`);
    } catch (e) { toast((e as Error).message, "error"); }
    setBusy(false);
  };
  const keep = async () => {
    try { setData(await api<View>("/strategy/results/keep", { collar })); toast("Kept your current strategy."); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const undo = async (id: string) => {
    try { setData(await api<View>("/strategy/results/undo", { id, collar })); } catch (e) { toast((e as Error).message, "error"); }
  };
  const flip = (id: string) => { const next = new Set(picked); if (next.has(id)) next.delete(id); else next.add(id); setChosen(next); };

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

      <CurrentStrategy collar={collar} applied={data.applied} timeline={data.timeline} onUndo={undo}
        summary={source ? { at: source.at, verdict: source.verdict } : null}
        run={{
          start, running, progress: data.task?.progress, notReady: data.not_ready,
          error: data.task?.status === "failed" ? plainError(data.task.error) : null,
          picker: data.models.hosts.length > 1 && !running && !data.not_ready ? (
            <select className="input w-auto py-2 text-sm" value={host || data.models.host || ""} onChange={(e) => setHost(e.target.value)} aria-label="Model for the analysis">
              {data.models.hosts.map((h) => <option key={h} value={h}>{HOST[h] ?? h} (best model)</option>)}
            </select>) : null,
        }} />

      {fresh && (
        <article className="card mb-5 p-5">
          <p className="flex items-center gap-2 text-xs font-medium text-teal-800"><Sparkles className="size-4" />New analysis, {day(fresh.at)}: what to change</p>
          <p className="mt-1.5 text-[17px] font-semibold leading-snug">{fresh.verdict}</p>
          <div className="mt-2"><Body a={fresh} apps={data.applications} /></div>

          <div className="mt-6 flex flex-wrap items-baseline justify-between gap-2">
            <h4 className="font-semibold">The changes it suggests</h4>
            <span className="text-xs text-muted">Untick any you don't want</span>
          </div>
          <ul className="mt-2 space-y-2">{fresh.suggestions.map((s) => {
            const on = picked.has(s.id);
            return (
              <li key={s.id}>
                <label className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 text-sm ${on ? "border-teal-600/60 bg-teal-50/30" : "border-line"}`}>
                  <input type="checkbox" className="mt-0.5 size-4 accent-teal-600" checked={on} onChange={() => flip(s.id)} />
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-1.5"><b className="font-medium">{s.title}</b><Chip s={s} /></span>
                    <span className="mt-0.5 block text-xs text-teal-800">{WHAT[s.change.type]}: {s.change.value}</span>
                    <span className="mt-0.5 block text-muted">{s.why}</span>
                  </span>
                </label>
              </li>);
          })}</ul>

          <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
            <div className="flex flex-wrap items-center gap-2">
              <button className="btn btn-primary" disabled={busy || picked.size === 0} onClick={implement}>
                {busy ? <Spinner className="size-4 text-white" /> : <CheckCircle2 className="size-4" />}Implement {picked.size} {picked.size === 1 ? "change" : "changes"}
              </button>
              <label className="flex items-center gap-2 text-sm text-muted">for
                <select className="input w-auto py-2 text-sm" value={forWriter} onChange={(e) => setWriter(e.target.value as Writer)} aria-label="Which writer gets these changes">
                  <option value="white">the white-collar writer</option><option value="blue">the blue-collar writer</option><option value="both">both writers</option>
                </select></label>
            </div>
            <button className="btn btn-quiet text-sm" onClick={keep}>Keep my current strategy</button>
          </div>
        </article>
      )}

      {past.length > 0 && (
        <div className="space-y-3">
          <h2 className="text-lg font-semibold">Past analyses</h2>
          {past.map((a) => {
            const done = a.suggestions.filter((s) => inForce.has(s.id)).length;
            return (
              <Fold key={a.at} title={<span className="block text-sm"><span className="text-xs text-muted">{day(a.at)}{typeof a.score === "number" && <>, scored {a.score}/10</>}{done > 0 && <>, {done} {done === 1 ? "change" : "changes"} in force</>}</span>
                <span className="mt-1 line-clamp-2 font-medium leading-snug">{a.verdict}</span></span>}>
                <Body a={a} apps={data.applications} />
                <h4 className="mt-5 font-semibold">What it suggested</h4>
                <ul className="mt-2 space-y-2">{a.suggestions.map((s) => (
                  <li key={s.id} className="rounded-xl border border-line p-3 text-sm">
                    <span className="flex flex-wrap items-center gap-1.5"><b className="font-medium">{s.title}</b><Chip s={s} />
                      {inForce.has(s.id) ? <span className="chip bg-emerald-50 text-emerald-800">In force</span> : <span className="chip bg-canvas text-muted">Not implemented</span>}</span>
                    <span className="mt-0.5 block text-xs text-teal-800">{WHAT[s.change.type]}: {s.change.value}</span>
                  </li>))}</ul>
              </Fold>);
          })}
        </div>
      )}

      {data.models.jobs.length > 0 && (
        <div className="mt-5">
          <Fold title={<span className="font-semibold">Which AI does what</span>} sub="The strongest model analyses your results; a faster one writes CVs and letters by the dozen.">
            <ul className="grid gap-2 text-sm sm:grid-cols-2">{data.models.jobs.map((j) => (
              <li key={j.job} className="rounded-xl bg-canvas px-3 py-2 ring-1 ring-inset ring-line">
                <span className="block">{j.job}</span>
                <span className="flex justify-between gap-2 text-xs"><b className="font-medium">{j.model}</b><span className="text-muted">{j.often}</span></span>
              </li>))}</ul>
          </Fold>
        </div>
      )}
    </section>
  );
}
