import { DocLink } from "../docLink";
import { Check, CircleSlash, ExternalLink, FileText, ImageIcon, ListChecks, Loader2, Pause, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ago, api, useApi } from "../api";
import { keepFresh } from "../fresh";
import NeedCard from "../components/NeedCard";
import { Empty, flag, useToast } from "../components/ui";
import { Plane } from "../components/motion";
import { BorderBeam } from "../components/magic";
import { AnimatePresence, motion } from "motion/react";
import { useQueue } from "../queue";
import { isLive, useRun, type RunCountry, type RunItem, type Stage } from "../run";

const STAGE: Record<Stage, { label: string; tone: string }> = {
  picked: { label: "Up next", tone: "text-muted" },
  reading: { label: "Reading the ad", tone: "text-sky-700" },
  writing: { label: "Writing CV and letter", tone: "text-teal-700" },
  sending: { label: "Sending", tone: "text-blue-700" },
  sent: { label: "Sent", tone: "text-emerald-700" },
  needs_you: { label: "Needs you", tone: "text-amber-700" },
  skipped: { label: "Skipped", tone: "text-faint" },
};
const WORKING: Stage[] = ["picked", "reading", "writing", "sending"];
const STEPS: Stage[] = ["reading", "writing", "sending", "sent"];

function CountryStep({ c, per, active, onPick }: { c: RunCountry; per: number; active: boolean; onPick: () => void }) {
  const pct = Math.min(100, (c.sent / per) * 100);
  return (
    <button onClick={onPick} className={`card relative min-w-[132px] flex-1 overflow-hidden p-3.5 text-left transition ${active ? "!bg-white/90 ring-2 ring-teal-500/30" : ""} ${c.state === "next" ? "opacity-60" : ""}`}>
      <div className="flex items-center gap-2 text-sm font-medium">
        <span aria-hidden>{flag(c.country)}</span>{c.name}
        {c.state === "done" && <Check className="ml-auto size-4 text-emerald-600" />}
        {c.state === "now" && <span className="live-dot ml-auto" />}
      </div>
      <div className="mt-2 text-[22px] font-semibold leading-none tabular-nums">{c.sent}<span className="text-sm font-normal text-faint"> / {per}</span></div>
      <div className="mt-1 text-xs text-muted">{c.state === "next" ? "Waiting" : `sent${c.program_sent ? ` · ${c.program_sent} program` : ""}${c.needs_you ? ` · ${c.needs_you} need you` : ""}`}</div>
      <div className="absolute inset-x-0 bottom-0 h-[3px] bg-teal-900/5"><div className="h-full bg-gradient-to-r from-emerald-400 to-teal-500 transition-[width] duration-700" style={{ width: `${pct}%` }} /></div>
    </button>
  );
}

function Progress({ stage }: { stage: Stage }) {
  const at = STEPS.indexOf(stage);
  return (
    <div className="flex items-center gap-1" aria-hidden>
      {STEPS.map((s, i) => {
        const done = i < at || stage === "sent";
        return (
          <span key={s} className="relative h-1 w-7 overflow-hidden rounded-full bg-teal-900/10">
            <motion.span className="absolute inset-0 origin-left rounded-full bg-emerald-500" initial={false}
              animate={{ scaleX: done ? 1 : 0 }} transition={{ duration: 0.5, ease: [0.22, 1, 0.36, 1] }} />
            {i === at && !done && (
              <motion.span className="absolute inset-y-0 w-1/2 rounded-full bg-teal-500 motion-reduce:hidden" animate={{ x: ["-100%", "220%"] }}
                transition={{ duration: 1.2, repeat: Infinity, ease: "easeInOut" }} />
            )}
          </span>
        );
      })}
    </div>
  );
}

type Answers = { answers: Record<string, string>; unanswered: string[]; sources: Record<string, number> };

/** What Visaly put in each field of the form, and which questions it couldn't answer. */
function AnswersPanel({ appId }: { appId: string }) {
  const { data } = useApi<Answers>(`/files/${appId}/answers.json`);
  if (!data) return <div className="py-3 text-xs text-muted">Loading answers…</div>;
  const rows = Object.entries(data.answers ?? {}).filter(([, v]) => String(v).trim());
  return (
    <div className="mt-3 rounded-2xl bg-white/60 p-4 ring-1 ring-inset ring-black/[.05]">
      <div className="text-xs text-muted">{rows.length} fields answered · from your profile and rules {data.sources?.rules ?? 0}, saved answers {data.sources?.bank ?? 0}, written for this job {data.sources?.model ?? 0}</div>
      <dl className="mt-3 space-y-3">
        {rows.map(([q, v]) => (
          <div key={q}>
            <dt className="text-xs font-medium text-ink/60">{q.replace(/\*\s*$/, "")}</dt>
            <dd className="mt-0.5 whitespace-pre-line text-sm text-ink/90">{String(v).length > 600 ? `${String(v).slice(0, 600)}…` : String(v)}</dd>
          </div>
        ))}
        {data.unanswered?.map((q) => (
          <div key={q}>
            <dt className="text-xs font-medium text-amber-700">{q.replace(/\*\s*$/, "")}</dt>
            <dd className="mt-0.5 text-sm text-amber-700/80">Not answered</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

const DOT = { amber: "bg-amber-500", teal: "bg-teal-500", emerald: "bg-emerald-500" };

function Group({ tone, title, count, note, empty, children }: { tone: keyof typeof DOT; title: string; count: number; note?: string; empty: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="flex items-center gap-2.5 text-[15px] font-semibold"><span className={`size-2 rounded-full ${DOT[tone]}`} />{title}<span className="rounded-full bg-teal-900/[.06] px-2 py-0.5 text-xs font-semibold tabular-nums text-ink/70">{count}</span></h2>
      {note && count > 0 && <p className="mt-1 text-xs text-muted">{note}</p>}
      {count === 0 ? <p className="mt-3 rounded-2xl border border-dashed border-line px-4 py-5 text-sm text-muted">{empty}</p>
        : <ul className="mt-3 space-y-3"><AnimatePresence initial={false}>{children}</AnimatePresence></ul>}
    </section>
  );
}

function Row({ id, beam, children }: { id: string; beam: boolean; children: React.ReactNode }) {
  return (
    <motion.li key={id} layout initial={{ opacity: 0, x: -28 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }}
      transition={{ duration: 0.6, ease: [0.2, 0.8, 0.2, 1] }} className="relative rounded-[18px]">
      {children}
      {beam && <BorderBeam size={110} duration={6} />}
    </motion.li>
  );
}

type Tab = { state: string; filled: number; missing: string[]; note: string };

function ItemRow({ item, need, reload, mine = false, tab }: { item: RunItem; need?: Parameters<typeof NeedCard>[0]["need"]; reload: () => void; mine?: boolean; tab?: Tab }) {
  const s = STAGE[item.stage];
  const working = WORKING.includes(item.stage) && item.stage !== "picked";
  const [open, setOpen] = useState<"answers" | "stop" | "after" | null>(null);
  const hasAfter = item.documents.some((d) => d.file === "after-submit.png");
  const docs = item.documents.filter((d) => d.file.endsWith(".pdf"));
  const toast = useToast();
  const [opening, setOpening] = useState(false);
  // the CV and letter exist, so the filled form can be opened for the candidate's own Submit
  const canSubmit = !!item.app_id && docs.length > 0 && (mine || item.stage === "needs_you" || item.stage === "skipped");
  const busyTab = !!tab && ["opening", "filling", "queued"].includes(tab.state);
  async function openForm() {
    setOpening(true);
    try {
      await api(`/handoff/${item.app_id}/fill`, {});
      toast("Opening the form in Visaly's browser, filled in. Check it and press Submit there.");
      reload();
    } catch (e) { toast((e as Error).message, "error"); } finally { setOpening(false); }
  }
  const hasAnswers = item.documents.some((d) => d.file === "answers.json");
  const hasStop = item.documents.some((d) => d.file === "blocker.png") && item.stage !== "sent";
  return (
    <div className="job-card !rounded-[18px] p-4" style={{ "--glow": item.stage === "sent" ? "16 185 129" : item.stage === "needs_you" ? "245 158 11" : "20 184 166" } as React.CSSProperties}>
      <div className="flex items-start gap-3.5">
        <div className="job-mark grid size-10 shrink-0 place-items-center rounded-xl text-[14px] font-semibold text-ink/80">{item.company[0]}</div>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="truncate text-[15px] font-semibold">{item.company}</div>
              <div className="truncate text-[13.5px] text-ink/80">{item.title}</div>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
                {item.lane && <span className={`rounded-md px-1.5 py-px font-medium ${item.lane === "program" ? "bg-emerald-500/10 text-emerald-700" : "bg-sky-500/10 text-sky-700"}`}>{item.lane === "program" ? "Program employer" : "Offers visas"}</span>}
                <span className="rounded-md bg-teal-900/[.05] px-1.5 py-px text-muted">{item.route}</span>
              </div>
            </div>
            {canSubmit && !need && (
              <button onClick={openForm} disabled={opening} className="btn btn-primary h-10 shrink-0 px-4">
                {opening || busyTab ? <Loader2 className="size-4 animate-spin" /> : <ExternalLink className="size-4" />}{busyTab ? "Filling the form…" : "Open the filled form"}
              </button>
            )}
            <div className={`flex shrink-0 items-center gap-1.5 text-xs font-medium ${s.tone} ${canSubmit ? "hidden" : ""}`}>
              {working && (item.stage === "sending" ? <Plane className="!size-3.5" /> : <Loader2 className="size-3.5 animate-spin" />)}
              {item.stage === "sent" && <Check className="size-3.5" />}
              {item.stage === "skipped" && <CircleSlash className="size-3.5" />}
              {item.stage === "sent" && item.by === "you" ? "Sent by you" : s.label}
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
            {item.stage !== "skipped" && item.stage !== "needs_you" && !mine && <Progress stage={item.stage} />}
            {working && item.progress && <span className="text-xs text-muted">{item.progress}</span>}
            {mine && !need && !tab && <span className="w-full text-[13px] text-ink/75">Visaly could not finish sending this one itself. Your CV and cover letter are ready: open the form, check what is filled in and press Submit.</span>}
            {!mine && item.stage === "skipped" && item.detail && <span className="w-full text-[13px] text-ink/75">{item.detail}</span>}
            {canSubmit && tab && !busyTab && (
              <span className="w-full text-[13px] text-ink/75">
                {tab.filled > 0 ? `${tab.filled} fields are filled in.` : tab.note || "The form is open in Visaly's browser."}
                {tab.missing.length > 0 && <> Still for you to answer: <b className="font-semibold">{tab.missing.slice(0, 4).join("; ")}{tab.missing.length > 4 ? ` and ${tab.missing.length - 4} more` : ""}</b>.</>}
                {tab.filled > 0 && tab.missing.length === 0 && " Check it and press Submit."}
              </span>
            )}
            {item.stage === "sent" && <span className="text-xs text-muted">{ago(item.at)}</span>}
            <span className="ml-auto flex items-center gap-3 text-xs">
              {hasAnswers && <button onClick={() => setOpen(open === "answers" ? null : "answers")} className="flex items-center gap-1 font-medium text-teal-700 hover:underline"><ListChecks className="size-3.5" />Answers</button>}
              {hasStop && <button onClick={() => setOpen(open === "stop" ? null : "stop")} className="flex items-center gap-1 font-medium text-amber-700 hover:underline"><ImageIcon className="size-3.5" />Where it stopped</button>}
              {hasAfter && <button onClick={() => setOpen(open === "after" ? null : "after")} className="flex items-center gap-1 font-medium text-teal-700 hover:underline"><ImageIcon className="size-3.5" />After sending</button>}
              {docs.map((d) => (
                <DocLink key={d.file} appId={item.app_id!} file={d.file} className="flex items-center gap-1 font-medium text-teal-700 hover:underline">
                  <FileText className="size-3.5" />{d.name}
                </DocLink>
              ))}
              {item.url && <a href={item.url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-muted hover:text-ink"><ExternalLink className="size-3.5" />Posting</a>}
            </span>
          </div>
        </div>
      </div>
      {open === "answers" && item.app_id && <AnswersPanel appId={item.app_id} />}
      {open === "stop" && item.app_id && (
        <a href={`/api/files/${item.app_id}/blocker.png`} target="_blank" rel="noreferrer" className="mt-3 block max-h-[420px] overflow-hidden rounded-2xl ring-1 ring-black/[.06]">
          <img src={`/api/files/${item.app_id}/blocker.png?${item.at}`} alt={`The form for ${item.company} when sending stopped`} className="w-full" />
        </a>
      )}
      {open === "after" && item.app_id && (
        <a href={`/api/files/${item.app_id}/after-submit.png`} target="_blank" rel="noreferrer" className="mt-3 block max-h-[420px] overflow-hidden rounded-2xl ring-1 ring-black/[.06]">
          <img src={`/api/files/${item.app_id}/after-submit.png?${item.at}`} alt={`${item.company}'s page right after sending`} className="w-full" />
        </a>
      )}
      {(item.stage === "needs_you" || mine) && need && <div className="mt-3"><NeedCard need={need} reload={reload} compact /></div>}
    </div>
  );
}

/** What the run is doing, on the Jobs page: your turn, in progress, submitted. */
const written = (i: RunItem) => i.stage === "skipped" && !!i.app_id && i.documents.some((d) => d.file.endsWith(".pdf"));

/** Waiting for the candidate: stopped for them, written but unsent, or listed as waiting
 * while nothing is working on it. One rule for the rows and for every count. */
const yours = (i: RunItem, waiting: Set<string>) => i.stage === "needs_you" || written(i)
  || (!!i.app_id && waiting.has(i.app_id) && i.stage !== "sent");

/** How many applications wait for the candidate's own click: the number every badge shows. */
export function useYourTurn() {
  const { data } = useApi<{ build?: string | null; counts: { needs_you: number } }>("/desk", 5000);
  useEffect(() => keepFresh(data?.build), [data?.build]); // on every page: the sidebar uses this count
  return data?.counts.needs_you ?? 0;
}

export default function RunPanel() {
  const { data, reload } = useRun(2000);
  const { data: queue, reload: reloadQueue } = useQueue(4000);
  const [pick, setPick] = useState<string | null>(null);
  const toast = useToast();
  const tabs: Record<string, Tab> | undefined = undefined;  // filled forms now open in Visaly's browser
  if (!data) return <div className="grid h-64 place-items-center"><Loader2 className="size-5 animate-spin text-teal-600" /></div>;
  const run = data.run;
  const needs = new Map((queue?.needs_you ?? []).map((n) => [n.application_id, n]));
  const inRun = new Set((run?.items ?? []).map((i) => i.app_id));
  const earlier = (queue?.needs_you ?? []).filter((n) => !inRun.has(n.application_id));
  const both = () => { reload(); reloadQueue(); };
  const control = async (path: string) => { try { await api(path, {}); reload(); } catch (e) { toast((e as Error).message, "error"); } };
  const country = pick ?? run?.country ?? run?.countries.at(-1)?.country ?? null;
  const live = isLive(run);
  const all = [...(run?.items ?? [])].reverse();
  const waiting = new Set(needs.keys());
  const mine = all.filter((i) => yours(i, waiting));
  const working = all.filter((i) => WORKING.includes(i.stage) && !yours(i, waiting));
  const sent = all.filter((i) => i.stage === "sent");
  const skipped = all.filter((i) => i.stage === "skipped" && !yours(i, waiting));

  const sub = !run ? "Left from earlier: these still need your click."
    : run.status === "running" ? `Working in ${run.countries[run.current]?.name ?? ""} · ${run.sent} sent so far · started ${ago(run.started_at)}`
    : run.status === "waiting" ? "Waiting. See the log for why."
    : run.status === "done" ? `Finished · ${run.sent} sent` : `Stopped · ${run.sent} sent`;

  if (!run && earlier.length === 0) return (
    <Empty title="Nothing is being applied to yet">Pick a batch under Find jobs and press Apply. Each application then shows here, step by step.</Empty>
  );
  return (
    <section id="progress" className="mb-9">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div><h2 className="text-lg font-semibold tracking-[-0.01em]">{run?.batch ? `Batch ${run.batch}: applications` : "Today's applications"}</h2><p className="text-sm text-muted">{sub}</p></div>
        {run?.status === "running" ? <button className="btn btn-ghost" onClick={() => control("/run/stop")}><Pause className="size-4" />Stop</button>
          : live || run?.status === "stopped" ? <button className="btn btn-ghost" onClick={() => control("/run/resume")}><Play className="size-4" />Resume</button> : null}
      </div>

      {(run || earlier.length > 0) && (
        <div className="space-y-9">
          <Group tone="amber" title="Your turn: open the filled form and press Submit" count={mine.length + earlier.length}
            empty="Nothing needs you. Forms Visaly can't submit itself appear here, already filled in."
            note="Each form is filled in and waiting. Open it, check it, press Submit. Visaly marks it sent when the confirmation page appears.">
            {mine.map((i) => <Row key={i.vacancy_id} id={i.vacancy_id} beam={false}><ItemRow item={i} mine tab={i.app_id ? tabs?.[i.app_id] : undefined} need={i.app_id ? needs.get(i.app_id) : undefined} reload={both} /></Row>)}
            {earlier.map((n) => <li key={n.application_id + n.type}><NeedCard need={n} reload={both} /></li>)}
          </Group>
          {run && (
            <>
              <Group tone="teal" title="Being prepared and sent" count={working.length}
                empty={live ? "Picking the next job…" : "Nothing is being prepared. Pick the next batch under Find jobs."}>
                {working.map((i) => <Row key={i.vacancy_id} id={i.vacancy_id} beam><ItemRow item={i} reload={both} /></Row>)}
              </Group>
              {sent.length > 0 && (
                <Link to="/jobs?tab=submitted" className="card flex items-center gap-3 px-5 py-4 text-sm transition hover:bg-canvas">
                  <span className="size-2 rounded-full bg-emerald-500" />
                  <span className="font-semibold">{sent.length} submitted from this batch</span>
                  <span className="text-muted">{sent.map((i) => i.company).join(", ")}</span>
                  <span className="ml-auto font-semibold text-teal-700">See submitted</span>
                </Link>
              )}
              {skipped.length > 0 && (
                <details className="group">
                  <summary className="cursor-pointer list-none text-sm font-semibold text-ink/70 marker:hidden">Skipped · {skipped.length} <span className="font-normal text-teal-700 group-open:hidden">Show</span></summary>
                  <ul className="mt-3 space-y-3">{skipped.map((i) => <li key={i.vacancy_id}><ItemRow item={i} reload={both} /></li>)}</ul>
                </details>
              )}
              <details className="group">
                <summary className="cursor-pointer list-none text-sm font-semibold text-ink/70">Countries, shortlists and the log <span className="font-normal text-teal-700 group-open:hidden">Show</span></summary>
                <div className="mt-4 flex gap-3 overflow-x-auto pb-1">
                  {run.countries.map((c) => <CountryStep key={c.country} c={c} per={run.per_country} active={c.country === country} onPick={() => setPick(c.country === run.country ? null : c.country)} />)}
                </div>
                <div className="mt-5 grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
                  <Shortlist c={run.countries.find((c) => c.country === country)} tried={new Set(run.items.map((i) => i.vacancy_id))} />
                  <ol className="card scroll-thin max-h-[520px] space-y-0 overflow-y-auto p-2">
                    {run.log.map((l, i) => (
                      <li key={i} className="flex gap-3 rounded-xl px-3 py-2 text-[13px]">
                        <span className="w-12 shrink-0 pt-px text-[11px] tabular-nums text-faint">{new Date(l.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                        <span className={`mt-1.5 size-1.5 shrink-0 rounded-full ${l.level === "done" ? "bg-emerald-500" : l.level === "warn" ? "bg-amber-500" : "bg-teal-900/20"}`} />
                        <span className="text-ink/80">{l.text}</span>
                      </li>
                    ))}
                  </ol>
                </div>
              </details>
            </>
          )}
        </div>
      )}

      {(queue?.retry_next_run.length ?? 0) > 0 && (
        <p className="mt-8 text-sm text-muted">{queue!.retry_next_run.length} earlier {queue!.retry_next_run.length === 1 ? "application" : "applications"} stopped because the form couldn't be found ({queue!.retry_next_run.map((n) => n.company).filter((c, i, a) => a.indexOf(c) === i).join(", ")}). That is fixed now, and the next run sends them again on its own.</p>
      )}

    </section>
  );
}

const CATEGORY_LABEL: Record<string, string> = { sales: "Sales & BD", delivery: "Project & delivery", customer_success: "Customer success", coordination: "Coordination" };

const SIZE_LABEL = { small: "Small employer", medium: "Mid-size employer", large: "Large employer" };

export function CollarTag({ collar, category }: { collar: string | null; category?: string | null }) {
  if (collar === "blue") return <span className="chip bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-200/70">Blue collar</span>;
  if (collar === "white") return <span className="chip bg-sky-50 text-sky-800 ring-1 ring-inset ring-sky-200/70">{category ? CATEGORY_LABEL[category] ?? "Your roles" : "Your roles"}</span>;
  return null;
}

function Shortlist({ c, tried }: { c?: RunCountry; tried: Set<string> }) {
  const [open, setOpen] = useState(false);
  if (!c || !c.shortlist) return null;
  const list = c.shortlist;
  const blue = list.filter((j) => j.collar === "blue").length;
  return (
    <div className="card mb-5 p-4">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center justify-between gap-3 text-left" aria-expanded={open}>
        <span>
          <span className="block text-sm font-semibold">{list.length} relevant jobs found in {c.name}</span>
          <span className="block text-xs text-muted">{list.length - blue} in your roles{blue ? `, ${blue} blue collar` : ""}. Visaly applies only from this list, best chance of an interview first.</span>
        </span>
        <span className="text-xs font-semibold text-teal-700">{open ? "Hide" : "Show list"}</span>
      </button>
      {open && (
        <ol className="mt-3 max-h-80 space-y-1 overflow-y-auto pr-1">
          {list.map((j, n) => (
            <li key={j.id} className={`flex items-center gap-2.5 rounded-lg px-2 py-1.5 text-[13px] ${tried.has(j.id) ? "opacity-50" : ""}`}>
              <span className="w-5 shrink-0 text-right tabular-nums text-faint">{n + 1}</span>
              <span className="min-w-0 flex-1 truncate"><b className="font-medium">{j.title}</b> <span className="text-muted">· {j.company}</span></span>
              {j.size && <span className="hidden text-[11px] text-faint sm:inline">{SIZE_LABEL[j.size]}</span>}
              {j.lane === "program" && <span className="chip bg-emerald-50 text-emerald-700">Program</span>}
              <CollarTag collar={j.collar} category={j.category} />
              {tried.has(j.id) && <span className="text-[11px] text-faint">tried</span>}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
