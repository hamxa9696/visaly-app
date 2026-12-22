import { ChevronDown, FileText, RefreshCw, Target, Undo2 } from "lucide-react";
import type { ReactNode } from "react";
import { api, useApi } from "../api";
import { Spinner, useToast } from "./ui";

type Collar = "white" | "blue";
export type Applied = { id: string; type: string; value: string; title: string; why: string; at: string; collar?: string };
type ReviewView = { reviews: { at: string; avoid_phrases?: string[] }[]; rules: string[]; off: string[] };

const day = (iso?: string) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" }) : "");
const JOBS: Record<string, string> = { focus_role: "Apply first for", stop_role: "Stop applying for", country_first: "Apply first in" };
const WRITER: Record<string, string> = { white: "white-collar", blue: "blue-collar" };
const TAG = { cv: "CVs", letter: "Cover letters", both: "CVs and letters" } as const;
const POSITIVE = new Set(["interview", "assessment", "offer"]);

/** Which of CVs and letters a rule is about, from its own words: a rule naming only one is for
 *  that one, every other rule is for both. */
function aims(text: string): "cv" | "letter" | "both" {
  const cv = /\bCVs?\b|résumé|resume/i.test(text);
  const letter = /\bletters?\b/i.test(text);
  return cv && !letter ? "cv" : letter && !cv ? "letter" : "both";
}

type Line = { key: string; text: ReactNode; since: string; from: string; undo?: () => void; undoLabel?: string; tag?: string };

function Lines({ items, empty }: { items: Line[]; empty: string }) {
  if (!items.length) return <p className="mt-2 text-sm text-muted">{empty}</p>;
  return (
    <ul className="mt-2 divide-y divide-line">{items.map((l) => (
      <li key={l.key} className="flex items-start justify-between gap-3 py-2.5 text-sm">
        <span className="min-w-0">{l.tag && <span className="chip mr-1.5 bg-canvas text-muted ring-1 ring-inset ring-line">{l.tag}</span>}{l.text}
          <span className="mt-0.5 block text-xs text-faint">Since {day(l.since)}, {l.from}</span></span>
        {l.undo && <button className="btn btn-ghost shrink-0 px-2 py-1 text-xs" onClick={l.undo}><Undo2 className="size-3.5" />{l.undoLabel ?? "Undo"}</button>}
      </li>))}</ul>
  );
}

function Tile({ n, label, tone = "" }: { n: number; label: string; tone?: string }) {
  return (
    <div className="rounded-xl bg-canvas px-3 py-2 ring-1 ring-inset ring-line">
      <div className={`text-xl font-semibold tabular-nums ${tone}`}>{n}</div>
      <div className="text-xs text-muted">{label}</div>
    </div>
  );
}

/** The strategy one writer follows now: what it is (from the analysis it came from), how many
 *  applications went out under it and what came back, which jobs it picks and how its CVs and
 *  cover letters are written, each line dated. The button that runs a new analysis sits here. */
export default function CurrentStrategy({ collar, applied, summary, timeline, onUndo, run }: {
  collar: Collar; applied: Applied[]; summary?: { at: string; verdict: string } | null; timeline: [string, string][];
  onUndo: (id: string) => void;
  run: { start: () => void; running: boolean; progress?: string | null; notReady: string | null; error?: string | null; picker?: ReactNode };
}) {
  const { data: review, setData } = useApi<ReviewView>("/review");
  const toast = useToast();
  const last = review?.reviews[review.reviews.length - 1];
  const rules = (review?.rules ?? []).filter((r) => !review?.off.includes(r));
  const switchOff = async (rule: string) => {
    try { setData(await api<ReviewView>("/review/rule", { rule, on: false })); toast("Rule switched off."); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const fromAnalysis = (a: Applied) => `from the analysis of your results${a.collar === "both" ? ", for both writers" : ""}`;

  const jobs: Line[] = applied.filter((a) => JOBS[a.type]).map((a) => ({
    key: a.id, text: <>{JOBS[a.type]}: <b className="font-medium">{a.value}</b></>, since: a.at, from: fromAnalysis(a), undo: () => onUndo(a.id) }));
  const writing: (Line & { aim: "cv" | "letter" | "both" })[] = [
    ...applied.filter((a) => a.type === "lead_with" || a.type === "writing_rule").map((a) => ({
      key: a.id, aim: aims(a.value), since: a.at, from: fromAnalysis(a), undo: () => onUndo(a.id),
      text: a.type === "lead_with" ? <>Open with: {a.value}</> : <>{a.value}</> })),
    ...rules.map((r) => ({ key: `rule-${r}`, aim: aims(r), text: <>{r}</>, since: last?.at ?? "", from: "from the CV and letter review",
      undo: () => switchOff(r), undoLabel: "Switch off" })),
  ];
  const dates = [...jobs, ...writing].map((l) => l.since).filter(Boolean).sort();
  const since = dates[dates.length - 1];
  const under = since ? timeline.filter(([sent]) => sent >= since) : timeline;
  const count = (s: string) => under.filter(([, st]) => st === s).length;
  const banned = last?.avoid_phrases ?? [];

  return (
    <details open className="group card mb-5 ring-2 ring-teal-600">
      <summary className="flex cursor-pointer list-none flex-wrap items-start justify-between gap-3 px-5 py-4 [&::-webkit-details-marker]:hidden">
        <div className="min-w-0 flex-1">
          <h2 className="flex items-center gap-2 text-lg font-semibold">Current strategy
            <ChevronDown className="size-5 shrink-0 text-muted transition-transform group-open:rotate-180" aria-hidden /></h2>
          <p className="text-sm text-muted">What the {WRITER[collar]} writer follows now{since ? `, in place since ${day(since)}` : ""}.</p>
        </div>
        <div className="flex flex-col items-end gap-1" onClick={(e) => e.preventDefault()}>
          <div className="flex flex-wrap items-center gap-2">
            {run.picker}
            <button className="btn btn-primary" disabled={run.running || !!run.notReady} onClick={run.start}>
              {run.running ? <><Spinner className="size-4 text-white" />Analysing…</> : <><RefreshCw className="size-4" />Run a new analysis</>}
            </button>
          </div>
          {run.running && run.progress && <p className="max-w-sm text-right text-xs text-teal-800">{run.progress}</p>}
          {!run.running && run.notReady && <p className="max-w-sm text-right text-xs text-muted">{run.notReady}</p>}
          {!run.running && run.error && <p className="max-w-sm text-right text-xs text-rose-700">{run.error}</p>}
        </div>
      </summary>

      <div className="space-y-5 px-5 pb-5">
        {summary && (
          <p className="text-[15px] leading-relaxed">{summary.verdict}
            <span className="mt-0.5 block text-xs text-faint">From the analysis of {day(summary.at)}.</span></p>
        )}
        <div>
          <p className="mb-2 text-xs font-medium text-muted">{since ? `Applications sent under this strategy (since ${day(since)})` : "Applications sent so far"}</p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            <Tile n={under.length} label="Sent" />
            <Tile n={under.filter(([, st]) => POSITIVE.has(st)).length} label="Interviews or tests" tone="text-emerald-700" />
            <Tile n={count("acknowledged")} label="Acknowledged" />
            <Tile n={count("rejected")} label="Rejected" tone={count("rejected") ? "text-rose-700" : ""} />
            <Tile n={count("waiting") + count("silent")} label="No answer yet" />
          </div>
          {since && <p className="mt-1.5 text-xs text-faint">{timeline.length} sent in all.</p>}
        </div>
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
          <section>
            <h3 className="flex items-center gap-2 font-semibold"><Target className="size-4 text-teal" />Which jobs Visaly picks</h3>
            <Lines items={jobs} empty="Every job that fits your goals and roles." />
          </section>
          <section>
            <h3 className="flex items-center gap-2 font-semibold"><FileText className="size-4 text-teal" />How CVs and cover letters are written</h3>
            <Lines items={[...writing].sort((a, b) => "cvbothletter".indexOf(a.aim) - "cvbothletter".indexOf(b.aim)).map((l) => ({ ...l, tag: TAG[l.aim] }))}
              empty="The standard way, from your confirmed facts." />
            {banned.length > 0 && <p className="mt-3 text-xs text-muted">Never written, in CVs or letters: {banned.map((p) => `“${p}”`).join(", ")}</p>}
          </section>
        </div>
        <p className="text-xs text-muted">None of this can add a claim that is not in your documents.</p>
      </div>
    </details>
  );
}
