import { ArrowRight, Play, Search } from "lucide-react";
import { motion } from "motion/react";
import { Link } from "react-router-dom";
import { ago, api, useApi, type Task } from "../api";
import { CountUp, Plane, Rise, Stagger } from "../components/motion";
import { BorderBeam, Globe, PLACES } from "../components/magic";
import { StepTrack, useFlow, type Step } from "../components/Flow";
import { Empty, Spinner, flag, useToast } from "../components/ui";
import { Countries, Pipeline, Replies, SentChart } from "../components/Dashboard";

type Overview = { ready: boolean; candidate: string; tasks: Task[] };
type Country = { country: string; name: string; total: number; new: number; with_route: number };
export type Stats = {
  jobs: { relevant: number; with_route: number; new_today: number; countries: Country[] };
  applications: { sent: number; sent_today: number; sent_week: number; queue: number; working: number; needs_you: number };
  replies: { total: number; interview: number; offer: number; rejected: number; acknowledged: number; rate: number | null };
  days: { day: string; sent: number }[];
  written?: number;
  by_country?: { country: string; name: string; sent: number; replied: number; interview: number }[];
  model: { calls_today: number; tokens_today: number };
  search: { on: boolean; last: string | null; next: string | null };
};
export type FindState = { on: boolean; last: string | null; next: string | null; running: { kind: string; progress: string | null; status: string }[]; last_result: { new?: number } | null; last_finished: string | null; wait_until?: string | null };

const EASE = [0.22, 1, 0.36, 1] as const;
const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; };
const when = (iso: string | null) => iso ? new Date(iso).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "";

function Tile({ label, value, hint, to, tone = "" }: { label: string; value: number; hint: string; to: string; tone?: string }) {
  return (
    <Rise className="h-full">
      <Link to={to} className="card card-hover group block h-full p-5">
        <div className="flex items-center justify-between text-sm text-muted">{label}<ArrowRight className="size-4 text-faint transition group-hover:translate-x-0.5 group-hover:text-teal" /></div>
        <div className={`mt-2 text-[40px] font-semibold leading-none tracking-[-0.03em] ${tone}`}><CountUp value={value} /></div>
        <div className="mt-2 text-xs text-muted">{hint}</div>
      </Link>
    </Rise>
  );
}

export default function Today() {
  const { data, loading } = useApi<Overview>("/overview?brief=1", 60000);
  const flow = useFlow();
  const { step, stats, find, run, needs, yours } = flow;
  const toast = useToast();

  if (loading && !data) return <div className="grid h-64 place-items-center"><Spinner /></div>;
  if (!data?.ready) return <Empty title="Let's set you up">Visaly needs your profile first. Ask Claude Code to "set me up" to add your CV and details.</Empty>;
  if (!stats || !find) return <div className="grid h-64 place-items-center"><Spinner /></div>;

  const first = data.candidate.split("-")[0];
  const line: Record<Step, string> = {
    start: "Start by finding today's jobs.",
    finding: "Finding today's jobs…",
    ready: "Today's jobs are ready. Apply batch by batch.",
    applying: `Applying in ${run?.countries[run.current]?.name ?? "your countries"}: ${run?.sent ?? 0} sent so far.`,
    yours: `${yours === 1 ? "One application needs" : `${yours} applications need`} your click to submit.`,
    done: `Today's run is finished: ${run?.sent ?? 0} sent.`,
  };
  const markers = stats.jobs.countries.filter((c) => PLACES[c.country])
    .map((c) => ({ location: PLACES[c.country], size: c.with_route ? 0.07 + Math.min(0.06, c.with_route / 1500) : 0.035 }));

  async function findNow() {
    try { await api("/find-jobs", { now: true }); toast("Searching for new jobs"); flow.reloadFind(); }
    catch (e) { toast((e as Error).message, "error"); }
  }

  return (
    <div>
      <motion.section initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, ease: EASE }}
        className="relative mb-5 overflow-hidden rounded-[24px] bg-deep text-white">
        <div className="pointer-events-none absolute -left-24 -top-28 size-80 rounded-full bg-emerald-400/20 blur-3xl" />
        {(step === "finding" || step === "applying") && <BorderBeam size={220} duration={9} colorFrom="#a7f3d0" colorTo="#7dd3fc" />}
        <div className="relative grid lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
          <div className="relative z-10 p-7 md:p-9">
            <p className="text-sm text-teal-100/75">{greeting()}{first ? `, ${first[0].toUpperCase()}${first.slice(1)}` : ""}</p>
            <h1 className="mt-2 max-w-lg text-[30px] font-semibold leading-[1.15] tracking-[-0.02em] md:text-[34px]">{line[step]}</h1>
            <div className="mt-6"><StepTrack step={step} dark /></div>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              {step === "start" && <button onClick={findNow} className="btn h-12 rounded-2xl bg-white px-5 text-[15px] text-deep hover:bg-teal-50"><Search className="size-4" />Find jobs</button>}
              {step === "finding" && <Link to="/jobs" className="btn h-12 rounded-2xl bg-white/10 px-5 text-[15px] text-white ring-1 ring-inset ring-white/25 hover:bg-white/20"><Search className="size-4" />See the search</Link>}
              {(step === "ready" || step === "done") && <Link to="/jobs#batches" className="btn h-12 rounded-2xl bg-white px-5 text-[15px] text-deep hover:bg-teal-50"><Play className="size-4 fill-current" />{step === "done" ? "Apply to the next batch" : "Apply to these jobs"}</Link>}
              {step === "applying" && <Link to="/jobs?tab=desk" className="btn h-12 rounded-2xl bg-white px-5 text-[15px] text-deep hover:bg-teal-50"><Plane />Watch progress</Link>}
              {step === "yours" && <Link to="/jobs?tab=desk" className="btn h-12 rounded-2xl bg-amber-300 px-5 text-[15px] text-deep hover:bg-amber-200">Open and submit<ArrowRight className="size-4" /></Link>}
              {step !== "start" && step !== "finding" && <Link to="/jobs" className="btn h-12 rounded-2xl bg-white/10 px-5 text-[15px] text-white ring-1 ring-inset ring-white/20 hover:bg-white/20">See the jobs</Link>}
            </div>
            <p className="mt-5 text-xs text-teal-100/70">
              {find.last_finished ? `Last job search ${ago(find.last_finished)}. ` : ""}{find.on ? `Searched again automatically${find.next ? ` ${when(find.next)}` : " every 24 hours"}.` : "The automatic daily search is off."}
            </p>
          </div>
          <div className="relative hidden min-h-[300px] lg:block">
            <Globe className="top-6 max-w-[460px] lg:left-auto lg:right-[-40px]" markers={markers} />
            <ul className="absolute bottom-5 right-6 z-10 flex flex-wrap justify-end gap-1.5">
              {stats.jobs.countries.filter((c) => c.with_route).map((c) => (
                <li key={c.country}><Link to={`/jobs?country=${c.country}`} className="flex items-center gap-1.5 rounded-full bg-white/10 px-2.5 py-1 text-xs backdrop-blur ring-1 ring-inset ring-white/15 transition hover:bg-white/20">
                  <span aria-hidden>{flag(c.country)}</span><b className="font-semibold">{c.with_route}</b><span className="sr-only">jobs with a visa route in {c.name}</span></Link></li>
              ))}
            </ul>
          </div>
        </div>
      </motion.section>

      <Stagger className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Tile label="Jobs for you" value={stats.jobs.with_route} to="/jobs" hint={`with a visa route, of ${stats.jobs.relevant.toLocaleString()} in your roles`} />
        <Tile label="Sent" value={stats.applications.sent} to="/applications" hint={`${stats.applications.sent_week} this week, ${stats.applications.sent_today} today`} tone="text-emerald-700" />
        <Tile label="Need your click" value={yours} to="/jobs?tab=desk" hint={yours ? "Filled in, waiting for your click" : "Nothing is waiting on you"} tone={yours ? "text-amber-600" : ""} />
        <Tile label="Replies" value={stats.replies.total} to="/replies"
          hint={stats.replies.total || stats.replies.acknowledged
            ? `${stats.replies.interview + stats.replies.offer} interview calls, ${stats.replies.acknowledged} confirmed they received it`
            : "None yet. Employers usually take 1 to 3 weeks"} tone="text-violet-700" />
      </Stagger>

      <div className="mb-5 grid gap-4 lg:grid-cols-3">
        <SentChart stats={stats} />
        <Pipeline stats={stats} />
      </div>
      <div className="mb-5 grid gap-4 lg:grid-cols-2">
        <Countries stats={stats} />
        <Replies stats={stats} />
      </div>

      {needs.length > 0 && (
        <Rise as="section" className="card attention relative overflow-hidden p-5">
          <div className="mb-2 flex items-center justify-between"><h2 className="font-semibold">Waiting for your click</h2><Link to="/jobs?tab=desk" className="text-sm font-semibold text-teal-700 hover:underline">Open all</Link></div>
          <ul className="divide-y divide-line">
            {needs.slice(0, 6).map((n) => (
              <li key={n.application_id + n.type}>
                <Link to="/jobs?tab=desk" className="group -mx-2 flex items-center gap-3 rounded-xl px-2 py-2.5 transition hover:bg-canvas">
                  <span className="size-2 shrink-0 rounded-full bg-amber-500" />
                  <div className="min-w-0 flex-1"><div className="truncate text-sm font-semibold">{n.company}</div><div className="truncate text-xs text-muted">{n.title}</div></div>
                  <ArrowRight className="size-4 text-faint transition group-hover:translate-x-0.5 group-hover:text-teal" />
                </Link>
              </li>
            ))}
          </ul>
        </Rise>
      )}
    </div>
  );
}

export function taskLabel(t: Task) {
  if (t.kind === "search") return `Search “${t.payload?.query || "all"}”`;
  if (t.kind === "daily") return "Daily job search";
  if (t.kind === "jobbank") return "Read Job Bank (Canada)";
  if (t.kind === "careers") return `Read careers page ${t.ref?.replace(/^https:\/\//, "").slice(0, 40)}`;
  if (t.kind === "prepare") return "Read job ad and prepare application";
  if (t.kind === "write") return "Write CV and cover letter";
  if (t.kind === "submit") return "Send application";
  if (t.kind === "write_ahead") return "Write CV and cover letter ahead";
  if (t.kind === "handover") return "Open the filled form for you";
  if (t.kind === "kb") return "Update what Visaly knows about you";
  if (t.kind === "read_ads") return "Read job ads";
  if (t.kind === "strategy") return "Build your strategy";
  if (t.kind === "review") return "Review your CVs and cover letters";
  if (t.kind === "fill_details") return "Read your details from your CV";
  if (t.kind === "fill_salary") return "Estimate salaries for your roles";
  if (t.kind === "fill_common") return "Answer common form questions from your documents";
  if (t.kind === "workable") return "Read Workable jobs";
  if (t.kind === "eures") return "Read EURES (EU job portal) jobs";
  if (t.kind === "boards") return "Read company job boards";
  if (t.kind === "s1jobs") return "Read Scottish jobs (s1jobs)";
  return t.kind.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}
