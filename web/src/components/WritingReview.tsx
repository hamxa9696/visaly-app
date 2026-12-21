import { CheckCircle2, ClipboardCheck, RefreshCw } from "lucide-react";
import { useEffect, useRef } from "react";
import { api, useApi } from "../api";
import { plainError } from "../pages/Activity";
import { Spinner, useToast } from "./ui";

type Problem = { where: "cv" | "letter"; issue: string; example: string; fix: string };
type Review = {
  at: string; writer: string; score: { cv: number; letter: number }; verdict: string; strengths: string[];
  problems: Problem[]; rules: string[]; avoid_phrases: string[]; applications: string[];
};
type View = {
  reviews: Review[]; rules: string[]; off: string[]; sent_total: number; since_last: number; every_days: number;
  new_sent: number; task: { status: string; error: string | null; progress: string | null } | null;
};

const when = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" });

function Score({ label, n }: { label: string; n: number }) {
  const tone = n >= 8 ? "text-emerald-700" : n >= 6 ? "text-amber-700" : "text-rose-700";
  return (
    <div className="rounded-2xl bg-canvas px-4 py-3 ring-1 ring-inset ring-line">
      <div className="text-xs text-muted">{label}</div>
      <div className={`text-[28px] font-semibold leading-tight tabular-nums ${tone}`}>{n}<span className="text-sm text-faint">/10</span></div>
    </div>
  );
}

/** A critical review of the latest CVs and letters by the best model, and the writing rules it
 *  gave: in use on every later CV and letter until the candidate switches one off. */
export default function WritingReview() {
  const { data, setData, reload } = useApi<View>("/review", 5000);
  const toast = useToast();
  const running = data?.task?.status === "queued" || data?.task?.status === "running";
  const was = useRef(false);
  useEffect(() => { if (was.current && !running) reload(); was.current = running; }, [running]); // eslint-disable-line
  if (!data) return null;
  const last = data.reviews[data.reviews.length - 1];
  const start = async () => {
    try { await api("/review", {}); reload(); toast("Reviewing your latest CVs and letters: one call to the best model, a few minutes."); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const flip = async (rule: string, on: boolean) => {
    try { setData(await api<View>("/review/rule", { rule, on })); } catch (e) { toast((e as Error).message, "error"); }
  };

  return (
    <section className="mt-8">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <div className="max-w-2xl">
          <h2 className="flex items-center gap-2 text-lg font-semibold"><ClipboardCheck className="size-5 text-teal" />Your CV and letter review</h2>
          <p className="mt-0.5 text-sm text-muted">
            The best model of your writer reads your latest CVs and cover letters with the jobs they were for, as a demanding recruiter would.
            Its rules are used on every CV and letter from then on. It runs by itself every {data.every_days} days once {data.new_sent} more applications were sent.
          </p>
        </div>
        <button className="btn btn-primary" disabled={running || data.sent_total < 2} onClick={start}>
          {running ? <><Spinner className="size-4 text-white" />Reviewing…</> : <><RefreshCw className="size-4" />{last ? "Review again now" : "Review my CVs and letters"}</>}
        </button>
      </div>
      {running && data.task?.progress && <p className="mb-3 text-sm text-teal-800">{data.task.progress}</p>}
      {data.task?.status === "failed" && !running && <p className="mb-3 rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{plainError(data.task.error)}</p>}

      {!last ? (
        <div className="card p-6 text-sm text-muted">{data.sent_total < 2 ? "The first review runs once two applications have been sent." : "No review yet. Press the button to get the first one."}</div>
      ) : (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
          <div className="card p-5">
            <div className="flex flex-wrap items-start gap-3">
              <Score label="CVs" n={last.score.cv} /><Score label="Cover letters" n={last.score.letter} />
              <p className="min-w-[220px] flex-1 text-sm">{last.verdict}
                <span className="mt-1 block text-xs text-faint">{when(last.at)}, {last.applications.length} applications, by {last.writer === "codex" ? "Codex" : "Claude"}</span></p>
            </div>
            {last.strengths.length > 0 && (
              <ul className="mt-4 space-y-1.5 text-sm">{last.strengths.map((s, i) => <li key={i} className="flex gap-2"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-emerald-600" />{s}</li>)}</ul>
            )}
            {last.problems.length > 0 && (
              <div className="mt-5">
                <h3 className="text-sm font-semibold">What to improve</h3>
                <ul className="mt-2 divide-y divide-line">{last.problems.map((p, i) => (
                  <li key={i} className="py-3 text-sm">
                    <span className="chip mr-2 bg-canvas text-muted">{p.where === "cv" ? "CV" : "Letter"}</span>{p.issue}
                    {p.example && <blockquote className="mt-1.5 border-l-2 border-line pl-3 text-xs italic text-muted">“{p.example}”</blockquote>}
                    <p className="mt-1.5 text-xs text-teal-800">Fix: {p.fix}</p>
                  </li>))}</ul>
              </div>
            )}
          </div>
          <div className="card p-5">
            <h3 className="text-sm font-semibold">Rules now used in your CVs and letters</h3>
            <p className="mt-0.5 text-xs text-muted">Added automatically. Switch one off if you disagree; your facts are never changed by them.</p>
            <ul className="mt-3 space-y-2">{data.rules.map((r) => {
              const on = !data.off.includes(r);
              return (
                <li key={r}>
                  <label className="flex cursor-pointer items-start gap-2.5 text-sm">
                    <input type="checkbox" className="mt-1 accent-teal-600" checked={on} onChange={(e) => flip(r, e.target.checked)} />
                    <span className={on ? "" : "text-faint line-through"}>{r}</span>
                  </label>
                </li>);
            })}</ul>
            {last.avoid_phrases.length > 0 && (
              <p className="mt-4 text-xs text-muted">No longer written: {last.avoid_phrases.map((p) => `“${p}”`).join(", ")}</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
