import { BrainCircuit, CheckCircle2, CircleHelp, Lightbulb, RefreshCw, Undo2, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, useApi } from "../api";
import { plainError } from "../pages/Activity";
import { Spinner, useToast } from "./ui";

type Change = { type: "writing_rule" | "lead_with" | "stop_role" | "focus_role" | "country_first"; value: string };
type Finding = { title: string; detail: string; kind: "working" | "not_working" | "unclear"; evidence: string[] };
type Suggestion = { id: string; title: string; why: string; change: Change };
type Review = { at: string; writer: string; tier: string; verdict: string; confidence: "low" | "medium" | "high"; findings: Finding[]; suggestions: Suggestion[] };
type Applied = Change & { id: string; title: string; why: string; at: string };
type Job = { kind: string; job: string; tier: string; model: string };
type Counts = { total: Record<string, number>; positive: number; answered: number };
type App = { title: string; company: string; country: string; status: string };
type View = {
  latest: Review | null; applied: Applied[]; counts: Counts; not_ready: string | null;
  models: { host: string | null; hosts: string[]; jobs: Job[] };
  applications: Record<string, App>;
  task: { status: string; error: string | null; progress: string | null } | null;
};

const when = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });
const WHAT: Record<Change["type"], string> = {
  writing_rule: "Rule for every CV and letter", lead_with: "CVs and letters lead with",
  stop_role: "Stop applying for", focus_role: "Apply first for", country_first: "Apply first in",
};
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

function Tally({ label, n, tone = "" }: { label: string; n: number; tone?: string }) {
  return (
    <div className="rounded-2xl bg-canvas px-4 py-3 ring-1 ring-inset ring-line">
      <div className="text-xs text-muted">{label}</div>
      <div className={`text-[26px] font-semibold leading-tight tabular-nums ${tone}`}>{n}</div>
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

/** What sent applications got back, read by the strongest model: findings, suggestions the
 *  candidate applies (they change which jobs are picked and how CVs are written), and which
 *  model does which job. */
export default function ResultsReview({ onApplied }: { onApplied?: () => void }) {
  const { data, setData, reload } = useApi<View>("/strategy/results", 5000);
  const toast = useToast();
  const [picked, setPicked] = useState<Set<string> | null>(null);
  const [host, setHost] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const running = data?.task?.status === "queued" || data?.task?.status === "running";
  const was = useRef(false);
  useEffect(() => { if (was.current && !running) { reload(); setPicked(null); } was.current = running; }, [running]); // eslint-disable-line
  if (!data) return null;
  const last = data.latest;
  const inForce = new Set(data.applied.map((a) => a.id));
  const open = (last?.suggestions ?? []).filter((s) => !inForce.has(s.id));
  const chosen = picked ?? new Set(open.map((s) => s.id));  // every new suggestion ticked to begin with
  const reviewer = data.models.jobs.find((j) => j.kind === "results_review");
  const t = data.counts.total;

  const start = async () => {
    try {
      await api("/strategy/results", host ? { host } : {}); reload();
      toast(`Reviewing your results with ${reviewer?.model ?? "the best model"}: one call, a few minutes.`);
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const apply = async () => {
    setBusy(true);
    try {
      const out = await api<View & { rebuilding: string | null }>("/strategy/results/apply", { ids: [...chosen] });
      setData(out); setPicked(null); onApplied?.();
      toast(out.rebuilding ? "Applied. Your strategy is being built again with these results." : "Applied.");
    } catch (e) { toast((e as Error).message, "error"); }
    setBusy(false);
  };
  const undo = async (id: string) => {
    try { setData(await api<View>("/strategy/results/undo", { id })); } catch (e) { toast((e as Error).message, "error"); }
  };
  const flip = (id: string) => {
    const next = new Set(chosen); if (next.has(id)) next.delete(id); else next.add(id); setPicked(next);
  };

  return (
    <section className="mb-8">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div className="max-w-2xl">
          <h2 className="flex items-center gap-2 text-lg font-semibold"><BrainCircuit className="size-5 text-teal" />What your applications are telling you</h2>
          <p className="mt-0.5 text-sm text-muted">
            The strongest model of your writer reads every sent application and what the employer answered (or that they didn't),
            finds what's working and what isn't, and suggests changes. The ones you apply change which jobs Visaly picks and how every CV and letter is written.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {data.models.hosts.length > 1 && !running && (
            <select className="input w-auto py-2 text-sm" value={host || data.models.host || ""} onChange={(e) => setHost(e.target.value)} aria-label="Model for the review">
              {data.models.hosts.map((h) => <option key={h} value={h}>{HOST[h] ?? h} (best model)</option>)}
            </select>
          )}
          <button className="btn btn-primary" disabled={running || !!data.not_ready} onClick={start} title={data.not_ready ?? undefined}>
            {running ? <><Spinner className="size-4 text-white" />Reviewing…</> : <><RefreshCw className="size-4" />{last ? "Improve my strategy again" : "Improve my strategy"}</>}
          </button>
        </div>
      </div>
      {running && data.task?.progress && <p className="mb-3 text-sm text-teal-800">{data.task.progress}</p>}
      {data.task?.status === "failed" && !running && <p className="mb-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{plainError(data.task.error)}</p>}

      <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Tally label="Sent" n={t.sent ?? 0} />
        <Tally label="Interviews or tests" n={data.counts.positive} tone={data.counts.positive ? "text-emerald-700" : ""} />
        <Tally label="Rejected" n={t.rejected ?? 0} tone={t.rejected ? "text-rose-700" : ""} />
        <Tally label="Acknowledged" n={t.acknowledged ?? 0} />
        <Tally label="No answer (14+ days)" n={t.silent ?? 0} />
        <Tally label="Sent recently" n={t.waiting ?? 0} />
      </div>
      {data.not_ready && !last && <div className="card mb-4 p-5 text-sm text-muted">{data.not_ready}</div>}

      {last && (
        <div className="space-y-4">
          <div className="card p-5">
            <p className="text-[15px] leading-relaxed">{last.verdict}</p>
            <p className="mt-1.5 text-xs text-faint">
              {when(last.at)}, by {reviewer && last.writer === data.models.host ? reviewer.model : HOST[last.writer] ?? last.writer}.
              {" "}How sure: <b className="font-medium">{last.confidence}</b>{last.confidence === "low" && ", as few employers have answered yet"}.
            </p>
          </div>

          <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-2">
            <div className="card p-5">
              <h3 className="font-semibold">Findings</h3>
              <ul className="mt-3 space-y-4">{last.findings.map((f, i) => {
                const k = KIND[f.kind] ?? KIND.unclear; const Icon = k.icon;
                return (
                  <li key={i} className="flex gap-2.5">
                    <Icon className={`mt-0.5 size-4 shrink-0 ${k.tone}`} aria-label={k.label} />
                    <div className="text-sm"><b className="font-medium">{f.title}</b><p className="mt-0.5 text-muted">{f.detail}</p>
                      <Evidence ids={f.evidence} apps={data.applications} /></div>
                  </li>);
              })}</ul>
            </div>

            <div className="card p-5">
              <h3 className="flex items-center gap-2 font-semibold"><Lightbulb className="size-4 text-amber-500" />Suggestions</h3>
              {open.length === 0 ? <p className="mt-2 text-sm text-muted">Every suggestion of this review is applied.</p> : (
                <>
                  <p className="mt-0.5 text-xs text-muted">Untick any you disagree with. Applied changes never add a claim that isn't in your documents.</p>
                  <ul className="mt-3 space-y-3">{open.map((s) => (
                    <li key={s.id}>
                      <label className="flex cursor-pointer items-start gap-2.5 text-sm">
                        <input type="checkbox" className="mt-1 accent-teal-600" checked={chosen.has(s.id)} onChange={() => flip(s.id)} />
                        <span><b className="font-medium">{s.title}</b>
                          <span className="block text-xs text-teal-800">{WHAT[s.change.type]}: {s.change.value}</span>
                          <span className="block text-muted">{s.why}</span></span>
                      </label>
                    </li>))}</ul>
                  <button className="btn btn-primary mt-4" disabled={busy || chosen.size === 0} onClick={apply}>
                    {busy ? <Spinner className="size-4 text-white" /> : <CheckCircle2 className="size-4" />}Apply {chosen.size} {chosen.size === 1 ? "change" : "changes"}
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {data.applied.length > 0 && (
        <div className="card mt-4 p-5">
          <h3 className="font-semibold">Changes in force</h3>
          <p className="mt-0.5 text-xs text-muted">Used for every batch and every CV and letter from now on.</p>
          <ul className="mt-3 divide-y divide-line">{data.applied.map((a) => (
            <li key={a.id} className="flex items-start justify-between gap-3 py-2.5 text-sm">
              <span><span className="text-xs text-muted">{WHAT[a.type]}:</span> <b className="font-medium">{a.value}</b>
                <span className="block text-xs text-faint">Applied {when(a.at)}. {a.why}</span></span>
              <button className="btn btn-ghost shrink-0 px-2 py-1 text-xs" onClick={() => undo(a.id)}><Undo2 className="size-3.5" />Undo</button>
            </li>))}</ul>
        </div>
      )}

      {data.models.jobs.length > 0 && (
        <div className="card mt-4 p-5">
          <h3 className="font-semibold">Which model does what</h3>
          <p className="mt-0.5 text-xs text-muted">The strongest model for reviews and your strategy (a few calls a week). A faster one for the CVs and letters written by the dozen, following the changes above.</p>
          <ul className="mt-3 grid gap-2 sm:grid-cols-2">{data.models.jobs.map((j) => (
            <li key={j.kind} className="flex items-center justify-between gap-3 rounded-xl bg-canvas px-3 py-2 text-sm ring-1 ring-inset ring-line">
              <span>{j.job}</span><span className="shrink-0 font-medium">{j.model}</span>
            </li>))}</ul>
        </div>
      )}
    </section>
  );
}
