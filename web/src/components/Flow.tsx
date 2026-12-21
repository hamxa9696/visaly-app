import { ArrowRight, Check, ExternalLink, Loader2, Play, RefreshCw, Search, Send } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { ago, api, useApi } from "../api";
import type { FindState, Stats } from "../pages/Today";
import { useQueue } from "../queue";
import { isLive, useRun } from "../run";
import { BorderBeam } from "./magic";
import { useToast } from "./ui";
import { useYourTurn } from "../pages/Run";

export type Step = "start" | "finding" | "ready" | "applying" | "yours" | "done";

const today = (iso?: string | null) => !!iso && new Date(iso).toDateString() === new Date().toDateString();

/** Where the candidate is in today's three steps: find jobs, apply, submit the ones left to them. */
export function useFlow() {
  const { data: find, reload: reloadFind } = useApi<FindState>("/find-jobs", 4000);
  const { data: stats } = useApi<Stats>("/stats", 8000);
  const { data: runState, reload: reloadRun } = useRun(4000);
  const { data: queue } = useQueue(5000);
  const run = runState?.run;
  const needs = queue?.needs_you ?? [];
  const yours = useYourTurn();  // the one count of what waits for the candidate
  const finding = (find?.running.length ?? 0) > 0;
  // searched in the last 24 hours: the next search waits until 24 hours have passed
  const found = !!find?.wait_until || today(find?.last_finished);
  const ranToday = !!run && today(run.started_at);
  const step: Step = finding ? "finding" : isLive(run) ? "applying" : yours ? "yours"
    : ranToday && run!.status === "done" ? "done" : found || (stats?.jobs.with_route ?? 0) > 0 && !!find?.last_finished ? "ready" : "start";
  return { step, find, stats, run, runState, needs, yours, reloadFind, reloadRun, searchedToday: found };
}

const STEPS = ["Find jobs", "Apply", "Submit yours"];
const AT: Record<Step, number> = { start: 0, finding: 0, ready: 1, applying: 1, yours: 2, done: 3 };

export function StepTrack({ step, dark = false }: { step: Step; dark?: boolean }) {
  const at = AT[step];
  return (
    <ol className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[13px]" aria-label="Today's steps">
      {STEPS.map((label, i) => {
        const done = i < at, now = i === at;
        return (
          <li key={label} className="flex items-center gap-2" aria-current={now ? "step" : undefined}>
            {i > 0 && <span className={`h-px w-6 ${done || now ? (dark ? "bg-teal-200/70" : "bg-teal-500/60") : dark ? "bg-white/20" : "bg-teal-900/15"}`} />}
            <span className={`grid size-[22px] place-items-center rounded-full text-[11px] font-semibold transition-colors ${
              done ? "bg-emerald-500 text-white" : now ? (dark ? "bg-white text-deep" : "bg-deep text-white") : dark ? "bg-white/10 text-white/60" : "bg-teal-900/[.07] text-muted"}`}>
              {done ? <Check className="size-3" strokeWidth={3} /> : i + 1}
            </span>
            <span className={now ? "font-semibold" : done ? "" : dark ? "text-white/55" : "text-muted"}>{label}</span>
          </li>
        );
      })}
    </ol>
  );
}

/** The card at the top of Jobs: one step at a time, one button. */
export function FlowCard({ onFound }: { onFound?: () => void }) {
  const toast = useToast();
  const flow = useFlow();
  const { step, find, stats, run, yours } = flow;
  const was = useRef(false);
  useEffect(() => { if (was.current && step !== "finding") onFound?.(); was.current = step === "finding"; }, [step]); // eslint-disable-line
  if (!find || !stats) return <div className="card mb-6 h-[196px] animate-pulse" />;

  const post = async (body: object, note: string) => {
    try { await api("/find-jobs", body); toast(note); flow.reloadFind(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const found = find.last_result?.new;
  const copy: Record<Step, { title: string; sub: string }> = {
    start: { title: "Find today's jobs", sub: "Visaly reads the sponsor lists, employer job boards and Job Bank for open jobs in your roles. It takes about ten minutes." },
    finding: { title: "Finding today's jobs", sub: find.running.find((r) => r.progress)?.progress ?? "Reading job boards and sponsor lists…" },
    ready: { title: "Today's jobs are ready to apply to",
      sub: `${find.last_finished ? `Last search ${ago(find.last_finished)}${found != null ? ` found ${found.toLocaleString()} new jobs` : ""}. ` : ""}They are sorted into batches below, best chance first. Apply to one batch at a time.` },
    applying: { title: `Applying in ${run?.countries[run.current]?.name ?? "your countries"}`, sub: `${run?.sent ?? 0} sent so far. Each one gets its own CV and cover letter.` },
    yours: { title: `${yours} ${yours === 1 ? "application needs" : "applications need"} you to press Submit`,
      sub: "The forms are filled in and waiting in a tab. Open each one, check it and press Submit." },
    done: { title: `Today's run is finished: ${run?.sent ?? 0} sent`, sub: "Everything that could be sent has been sent. New jobs are searched again tomorrow." },
  };
  const busy = step === "finding" || step === "applying";

  return (
    <section className="card relative mb-6 overflow-hidden p-6 md:p-7" aria-live="polite">
      {busy && <BorderBeam size={140} duration={7} />}
      <div className="relative">
        <div>
          <StepTrack step={step} />
          <h2 className="mt-4 text-[24px] font-semibold leading-tight tracking-[-0.02em]">{copy[step].title}</h2>
          <p className="mt-1.5 max-w-xl text-sm text-muted">{copy[step].sub}</p>
          <div className="mt-5 flex flex-wrap items-center gap-2.5">
            {step === "start" && <button className="btn btn-primary h-11 px-5" onClick={() => post({ now: true }, "Searching for new jobs")}><Search className="size-4" />Find jobs</button>}
            {step === "finding" && <button className="btn btn-primary h-11 px-5" disabled><Loader2 className="size-4 animate-spin" />Searching…</button>}
            {(step === "ready" || step === "done") && <a href="#batches" className="btn btn-primary h-11 px-5"><Send className="size-4" />{step === "done" ? "Apply to the next batch" : "Apply to these jobs"}</a>}
            {step === "applying" && <Link to="/jobs?tab=desk" className="btn btn-primary h-11 px-5"><Play className="size-4 fill-current" />See progress</Link>}
            {step === "yours" && <Link to="/jobs?tab=desk" className="btn btn-primary h-11 px-5"><ExternalLink className="size-4" />Open and submit</Link>}
            {(step === "ready" || step === "done" || step === "yours") && !find.wait_until && <button className="btn btn-ghost h-11" onClick={() => post({ now: true }, "Searching for new jobs")}><RefreshCw className="size-4" />Find today's jobs</button>}
            {step === "yours" && <a href="#batches" className="btn btn-ghost h-11">Next batch<ArrowRight className="size-4" /></a>}
            {step !== "finding" && find.wait_until && <span className="text-xs text-muted">Next search from {new Date(find.wait_until).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })}</span>}
          </div>
        </div>
      </div>
      <label className="relative mt-5 flex w-fit cursor-pointer items-center gap-2 border-t border-line pt-4 text-xs text-muted">
        <input type="checkbox" className="size-3.5 accent-teal-600" checked={find.on} onChange={(e) => post({ on: e.target.checked }, e.target.checked ? "Daily search is on" : "Daily search is off")} />
        Find jobs automatically once every 24 hours while Visaly is open{find.on && find.next ? ` (next ${new Date(find.next).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })})` : ""}
      </label>
    </section>
  );
}
