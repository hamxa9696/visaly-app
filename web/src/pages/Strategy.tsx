import { Compass, Factory, Flag, ListChecks, RefreshCw, Sparkles, ThumbsDown } from "lucide-react";
import { plainError } from "./Activity";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi, type Task } from "../api";
import { PageHeader, Spinner, useToast } from "../components/ui";
import ResultsReview from "../components/ResultsReview";
import WritingReview from "../components/WritingReview";

type Fit = "strong" | "good" | "stretch";
type Role = { title: string; fit: Fit; why: string; search_terms?: string[]; seniority?: string; evidence_text?: string[] };
type Industry = { name: string; fit: Fit; why: string; kinds_of_employers?: string[]; sponsorship?: string; evidence_text?: string[] };
type Plan = {
  summary: string; roles: Role[]; industries: Industry[]; countries?: { code: string; why: string }[];
  emphasise: string[]; avoid?: { what: string; why: string }[]; next_steps: string[]; built_at: string; writer: string;
};
type Saved = { strategy: Plan | null; can_build: boolean; stale: boolean };

const FIT: Record<Fit, { label: string; tone: string }> = {
  strong: { label: "Strong fit", tone: "bg-emerald-50 text-emerald-800 ring-emerald-200" },
  good: { label: "Good fit", tone: "bg-sky-50 text-sky-800 ring-sky-200" },
  stretch: { label: "Stretch", tone: "bg-amber-50 text-amber-800 ring-amber-200" },
};
const SPONSOR: Record<string, string> = { often: "Often sponsors visas", sometimes: "Sometimes sponsors visas", rarely: "Rarely sponsors visas" };
const COUNTRY: Record<string, string> = {
  CA: "Canada", GB: "United Kingdom", IE: "Ireland", NL: "Netherlands", FI: "Finland", FR: "France", IT: "Italy",
  CH: "Switzerland", DE: "Germany", SE: "Sweden", DK: "Denmark", NO: "Norway", ES: "Spain", PT: "Portugal", BE: "Belgium",
  AT: "Austria", PL: "Poland", US: "United States", AU: "Australia", NZ: "New Zealand", AE: "United Arab Emirates", SG: "Singapore",
};

function FitChip({ fit }: { fit: Fit }) {
  const f = FIT[fit] ?? FIT.good;
  return <span className={`chip shrink-0 ring-1 ring-inset ${f.tone}`}>{f.label}</span>;
}

function Evidence({ lines }: { lines?: string[] }) {
  const [open, setOpen] = useState(false);
  if (!lines?.length) return null;
  return (
    <div className="mt-2 text-xs">
      <button onClick={() => setOpen(!open)} className="text-teal-700 hover:underline">{open ? "Hide" : "Based on"} {lines.length} {lines.length === 1 ? "fact" : "facts"} from your documents</button>
      {open && <ul className="mt-1.5 space-y-1 border-l-2 border-teal/30 pl-3 text-muted">{lines.map((l, i) => <li key={i}>{l}</li>)}</ul>}
    </div>
  );
}

export default function Strategy() {
  const { data, reload } = useApi<Saved>("/strategy");
  const { data: tasks } = useApi<Task[]>("/tasks", 4000);
  const toast = useToast();
  const running = tasks?.find((t) => t.kind === "strategy" && (t.status === "queued" || t.status === "running"));
  const last = tasks?.find((t) => t.kind === "strategy");
  const [was, setWas] = useState<string | undefined>();
  if (was && !running) { setWas(undefined); reload(); }
  if (running && !was) setWas(running.id);

  async function build() {
    try { await api("/strategy/build", {}); toast("Building your strategy: one AI call, a minute or two."); }
    catch (e) { toast((e as Error).message, "error"); }
  }
  const plan = data?.strategy;
  return (
    <div className="max-w-5xl">
      <PageHeader title="Your strategy" sub="What your applications are telling you and what to change, the roles and industries that suit you best, and how your CVs and letters are doing." />
      <ResultsReview onApplied={reload} strategySummary={data?.strategy?.summary} />
      {!data ? <Spinner /> : !data.can_build && !plan ? (
        <div className="card p-6 text-sm">
          <p className="font-medium">Visaly needs to know you first.</p>
          <p className="mt-1 text-muted">Add your documents, update what Visaly knows, and confirm it. Then your strategy can be built.</p>
          <Link to="/documents" className="btn btn-primary mt-4 inline-flex">Go to Documents</Link>
        </div>
      ) : (
        <>
          <div className="card mb-5 flex flex-wrap items-center gap-3 px-5 py-4">
            <div className="min-w-[240px] flex-1 text-sm">
              {running ? <span className="flex items-center gap-2"><Spinner />{running.progress || "Building your strategy…"}</span>
                : plan ? <span className="text-muted">Built {new Date(plan.built_at).toLocaleDateString(undefined, { day: "numeric", month: "long" })} with {plan.writer === "codex" ? "Codex" : plan.writer === "claude" ? "Claude" : plan.writer}.{data.stale && <b className="ml-1 font-medium text-amber-800">What Visaly knows has changed since: rebuild it.</b>}</span>
                : <span><b className="font-semibold">No strategy yet.</b> <span className="text-muted">Visaly reads your confirmed facts and goals in one AI call (about a minute) and suggests the roles and industries that suit you best, and where they hire people who need a visa.</span></span>}
              {last?.status === "failed" && !running && <span className="mt-1 block text-rose-700">{plainError(last.error)}</span>}
            </div>
            {!running && <button onClick={build} className="btn btn-primary"><RefreshCw className="size-4" />{plan ? "Build it again" : "Build my strategy"}</button>}
          </div>

          {plan && (
            <div className="space-y-5">
              <section className="card p-6">
                <h2 className="flex items-center gap-2 font-semibold"><Sparkles className="size-4 text-teal" />In short</h2>
                <p className="mt-2 max-w-3xl text-[15px] leading-relaxed">{plan.summary}</p>
              </section>

              <div className="grid gap-5 lg:grid-cols-2">
                <section className="card p-5">
                  <h2 className="mb-3 flex items-center gap-2 font-semibold"><Compass className="size-4 text-teal" />Roles to aim for</h2>
                  <ol className="space-y-4">{plan.roles.map((r) => (
                    <li key={r.title}>
                      <div className="flex items-start justify-between gap-3">
                        <h3 className="font-medium">{r.title}{r.seniority && <span className="ml-1.5 text-xs font-normal text-faint">{r.seniority}</span>}</h3>
                        <FitChip fit={r.fit} />
                      </div>
                      <p className="mt-1 text-sm leading-relaxed text-muted">{r.why}</p>
                      {!!r.search_terms?.length && <p className="mt-1.5 text-xs text-faint">Also called: {r.search_terms.join(", ")}</p>}
                      <Evidence lines={r.evidence_text} />
                    </li>
                  ))}</ol>
                </section>
                <section className="card p-5">
                  <h2 className="mb-3 flex items-center gap-2 font-semibold"><Factory className="size-4 text-teal" />Industries that suit you</h2>
                  <ol className="space-y-4">{plan.industries.map((x) => (
                    <li key={x.name}>
                      <div className="flex items-start justify-between gap-3">
                        <h3 className="font-medium">{x.name}</h3>
                        <FitChip fit={x.fit} />
                      </div>
                      <p className="mt-1 text-sm leading-relaxed text-muted">{x.why}</p>
                      {!!x.kinds_of_employers?.length && <p className="mt-1.5 text-xs text-faint">Look at: {x.kinds_of_employers.join(", ")}</p>}
                      {x.sponsorship && <p className="mt-0.5 text-xs text-faint">{SPONSOR[x.sponsorship] ?? x.sponsorship}</p>}
                      <Evidence lines={x.evidence_text} />
                    </li>
                  ))}</ol>
                </section>
              </div>

              {!!plan.countries?.length && (
                <section className="card p-5">
                  <h2 className="mb-3 flex items-center gap-2 font-semibold"><Flag className="size-4 text-teal" />Where to apply first</h2>
                  <ol className="grid gap-3 sm:grid-cols-2">{plan.countries.map((c) => (
                    <li key={c.code} className="text-sm"><b className="font-medium">{COUNTRY[c.code] ?? c.code}</b><span className="block text-muted">{c.why}</span></li>
                  ))}</ol>
                </section>
              )}

              <div className="grid gap-5 lg:grid-cols-3">
                <section className="card p-5">
                  <h2 className="mb-2 font-semibold">Lead with</h2>
                  <ul className="list-disc space-y-1.5 pl-4 text-sm">{plan.emphasise.map((e, i) => <li key={i}>{e}</li>)}</ul>
                </section>
                {!!plan.avoid?.length && (
                  <section className="card p-5">
                    <h2 className="mb-2 flex items-center gap-2 font-semibold"><ThumbsDown className="size-4 text-rose-500" />Better avoided</h2>
                    <ul className="space-y-2 text-sm">{plan.avoid.map((a, i) => <li key={i}><b className="font-medium">{a.what}</b><span className="block text-muted">{a.why}</span></li>)}</ul>
                  </section>
                )}
                <section className="card p-5">
                  <h2 className="mb-2 flex items-center gap-2 font-semibold"><ListChecks className="size-4 text-teal" />Next two weeks</h2>
                  <ol className="list-decimal space-y-1.5 pl-4 text-sm">{plan.next_steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
                </section>
              </div>
            </div>
          )}
        </>
      )}
      <WritingReview />
    </div>
  );
}
