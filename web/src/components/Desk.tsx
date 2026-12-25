import { DocLink } from "../docLink";
import {
  Check, CheckCheck, CircleSlash, Clock, Copy, ExternalLink, FolderOpen, FileText, HelpCircle, KeyRound, ListChecks, Loader2, Mail,
  MousePointerClick, Pause, Play, RotateCw, SearchCheck, Send, ShieldAlert, XCircle,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ago, api, useApi } from "../api";
import { Empty, flag, folderApp, type MailResult, composeNotice, draftsNotice, mailOpened, statusLabel, useNotice, useToast } from "./ui";

type Tone = "teal" | "amber" | "green" | "grey" | "red";
type Code = "working" | "queued" | "answer" | "signin" | "robot" | "submit" | "email" | "confirm" | "posting" | "ready" | "stuck" | "board" | "sent" | "sent_you" | "skipped" | "failed";
type Doc = { file: string; name: string };
type Base = { app_id: string | null; vacancy_id?: string | null; company: string; title: string; country?: string | null; url?: string | null; documents: Doc[]; code: Code };
type NowRow = Base & { task_id: string | null; step: string; progress: string | null; since: string | null };
type Action = "answer" | "open" | "retry" | "mail" | "sent" | "own" | "files" | "posting";
type NeedRow = Base & {
  headline: string; todo: string; actions: Action[]; questions: string[]; at: string | null; batch?: number | null;
  tab: { state: string; filled: number; missing: string[]; note: string; home?: string | null } | null;
  answers: { label: string; value: string }[];
};
type SentRow = Base & { at: string; status: string; proof: string | null; can_take_back: boolean };
type SkippedRow = Base & { reason: string };
type FailedRow = Base & { reason: string; step?: string | null };
export type DeskView = {
  codes: Record<Code, { label: string; tone: Tone }>;
  steps: { id: string; label: string }[];
  run: { batch: number | null; status: string; started_at: string | null; sent: number } | null;
  now: NowRow[]; needs_you: NeedRow[]; later: { app_id: string; company: string }[]; sent: SentRow[]; skipped: SkippedRow[]; failed?: FailedRow[];
  log: { at: string; text: string; level: string }[];
  counts: { working: number; needs_you: number; sent: number; skipped: number; failed?: number };
  declines?: { code: string; label: string }[];
};

export const useDesk = (every = 2000) => useApi<DeskView>("/desk", every);

const TONE: Record<Tone, { chip: string; dot: string; edge: string }> = {
  teal: { chip: "bg-teal-500/10 text-teal-800 ring-teal-600/20", dot: "bg-teal-500", edge: "before:bg-teal-500" },
  amber: { chip: "bg-amber-400/20 text-amber-900 ring-amber-500/30", dot: "bg-amber-500", edge: "before:bg-amber-400" },
  green: { chip: "bg-emerald-500/10 text-emerald-800 ring-emerald-600/20", dot: "bg-emerald-500", edge: "before:bg-emerald-500" },
  grey: { chip: "bg-slate-500/10 text-slate-600 ring-slate-500/15", dot: "bg-slate-400", edge: "before:bg-slate-300" },
  red: { chip: "bg-rose-500/10 text-rose-800 ring-rose-600/20", dot: "bg-rose-500", edge: "before:bg-rose-500" },
};
const STEP_NAME: Record<string, string> = { read: "reading the ad", write: "writing the CV and letter", send: "filling the form" };
const ICON: Record<Code, typeof Check> = {
  working: Loader2, queued: Clock, answer: HelpCircle, signin: KeyRound, robot: ShieldAlert, submit: MousePointerClick,
  email: Mail, confirm: SearchCheck, posting: ExternalLink, ready: Send, stuck: Mail, board: RotateCw, sent: Check, sent_you: CheckCheck, skipped: CircleSlash, failed: XCircle,
};

/** The status code of a row: one colour and one short label, the same everywhere. */
function CodeChip({ code, view }: { code: Code; view: DeskView }) {
  const { label, tone } = view.codes[code];
  const Icon = ICON[code];
  return (
    <span className={`inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-[11.5px] font-semibold ring-1 ring-inset ${TONE[tone].chip}`}>
      <Icon className={`size-3.5 ${code === "working" ? "animate-spin" : ""}`} />{label}
    </span>
  );
}

const who = (r: Base) => <>{r.country ? <span aria-hidden className="mr-1.5">{flag(r.country)}</span> : null}<span className="font-semibold">{r.company}</span>{r.company && r.title ? <span className="text-ink/70"> · {r.title}</span> : r.title}</>;

function Band({ id, tone, title, count, hint, children }: { id: string; tone: Tone; title: string; count: number; hint: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-6">
      <div className="mb-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 id={`${id}-title`} className="flex items-center gap-2.5 text-[17px] font-semibold tracking-[-0.01em]">
          <span className={`size-2.5 rounded-full ${TONE[tone].dot}`} />{title}
          <span className="text-[15px] font-normal tabular-nums text-muted">{count}</span>
        </h3>
        <p className="text-[13px] text-muted">{hint}</p>
      </div>
      {children}
    </section>
  );
}

/** The four steps of one application, with the one in hand lit. */
function Steps({ view, row }: { view: DeskView; row: NowRow }) {
  const pressing = /pressing submit/i.test(row.progress ?? "");
  const at = pressing ? 3 : Math.max(0, view.steps.findIndex((s) => s.id === row.step));
  return (
    <ol className="flex flex-wrap items-center gap-x-1.5 gap-y-2 text-[12.5px]" aria-label="Steps of this application">
      {view.steps.map((s, i) => (
        <li key={s.id} className="flex items-center gap-1.5" aria-current={i === at ? "step" : undefined}>
          {i > 0 && <span className={`h-px w-5 ${i <= at ? "bg-teal-500/70" : "bg-teal-900/15"}`} />}
          <span className={`grid size-5 place-items-center rounded-full text-[10.5px] font-semibold ${i < at ? "bg-emerald-500 text-white" : i === at ? "bg-deep text-white" : "bg-teal-900/[.07] text-muted"}`}>
            {i < at ? <Check className="size-3" strokeWidth={3} /> : i + 1}
          </span>
          <span className={i === at ? "font-semibold text-ink" : i < at ? "text-ink/70" : "text-muted"}>{s.label}</span>
        </li>
      ))}
    </ol>
  );
}

function Docs({ row }: { row: Base }) {
  const docs = row.documents.filter((d) => d.file.endsWith(".pdf"));
  const answers = row.documents.some((d) => d.file === "answers.json");
  if (!row.app_id) return null;
  return (
    <span className="flex flex-wrap items-center gap-x-3.5 gap-y-1 text-xs">
      {docs.map((d) => <DocLink key={d.file} appId={row.app_id!} file={d.file} className="flex items-center gap-1 font-medium text-teal-700 hover:underline"><FileText className="size-3.5" />{d.name}</DocLink>)}
      {answers && <Link to={`/applications/${row.app_id}`} className="flex items-center gap-1 font-medium text-teal-700 hover:underline"><ListChecks className="size-3.5" />Answers</Link>}
      {row.url && <a href={row.url} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-muted hover:text-ink"><ExternalLink className="size-3.5" />Posting</a>}
    </span>
  );
}

/** Cards by the batch they were prepared in, newest batch first; those from before batches
 * were remembered come last. */
function byBatch(rows: NeedRow[]): [number | null, NeedRow[]][] {
  const groups = new Map<number | null, NeedRow[]>();
  for (const r of rows) groups.set(r.batch ?? null, [...(groups.get(r.batch ?? null) ?? []), r]);
  return [...groups.entries()].sort(([a], [b]) => (b ?? -1) - (a ?? -1));
}

/** One batch's applications that wait for the candidate, with Send all for those Visaly can
 * send again by itself. */
function BatchGroup({ batch, rows, view, reload }: { batch: number | null; rows: NeedRow[]; view: DeskView; reload: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  // not "confirm" (it may have gone) nor "stuck" (the email still sits in the Outbox: sending
  // again could send it twice); each card's own button is there for those
  const sendable = rows.filter((r) => r.app_id && r.actions.includes("retry") && r.code !== "confirm" && r.code !== "stuck");
  const sendAll = async () => {
    setBusy(true);
    // one that cannot be sent again (sent meanwhile, documents gone) no longer stops the rest
    let queued = 0;
    const failed: string[] = [];
    try {
      for (const r of sendable) {
        try { await api(`/queue/${r.app_id}/retry`, {}); queued += 1; }
        catch (e) { failed.push(`${r.company || r.title}: ${(e as Error).message}`); }
      }
      if (!failed.length) toast(`Sending ${queued}. Watch them under Working on now.`);
      else toast(`${queued ? `Sending ${queued}. ` : ""}${failed.length} could not be sent again: ${failed.slice(0, 2).join(" ")}${failed.length > 2 ? ` And ${failed.length - 2} more.` : ""}`, "error");
      reload();
    } finally { setBusy(false); }
  };
  return (
    <section className="mb-5">
      <div className="mb-2 flex flex-wrap items-center gap-3">
        <h4 className="text-[14px] font-semibold">{batch ? `Batch ${batch}` : "Earlier batches"}</h4>
        <span className="text-xs text-muted">{rows.length} {rows.length === 1 ? "application" : "applications"}</span>
        {sendable.length > 1 && <button onClick={sendAll} disabled={busy} className="btn btn-ghost ml-auto h-8 px-3 text-xs">
          {busy ? <Loader2 className="size-3.5 animate-spin" /> : <Send className="size-3.5" />}Send all {sendable.length}
        </button>}
      </div>
      <ul className="space-y-3">{rows.map((r) => <NeedCard key={r.app_id} row={r} view={view} reload={reload} />)}</ul>
    </section>
  );
}

/** One application that waits for the candidate: the code, what to do in one sentence, one main button. */
function NeedCard({ row, view, reload }: { row: NeedRow; view: DeskView; reload: () => void }) {
  const toast = useToast();
  const notice = useNotice();
  const [busy, setBusy] = useState<Action | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [copied, setCopied] = useState<string | null>(null);
  const filling = !!row.tab && ["opening", "filling", "queued"].includes(row.tab.state);
  const act = async (a: Action) => {
    setBusy(a);
    try {
      if (a === "posting") {
        // in Visaly's browser, beside the filled forms; the everyday browser only when it cannot open
        try { await api(`/applications/${row.app_id}/posting`, {}); toast("The posting is open in Visaly's browser."); }
        catch (e) { if (row.url) window.open(row.url, "_blank", "noopener"); toast(`${(e as Error).message} It opened in your usual browser instead.`, "error"); }
        return;
      }
      if (a === "retry") { await api(`/queue/${row.app_id}/retry`, {}); toast("Visaly is sending it again. Watch it under Working on now."); }
      if (a === "sent") { await api(`/applications/${row.app_id}/outcome`, { status: "submitted" }); toast("Marked as sent."); }
      if (a === "mail") { const r = await api<MailResult>("/run/mail", { app_id: row.app_id }); if (r.opened === "drafts") notice(draftsNotice(r)); else if (r.opened === "compose") notice(composeNotice(r)); else toast(mailOpened(r.opened)); }
      if (a === "own") { await api(`/handoff/${row.app_id}/fill`, {}); toast("Visaly is opening the form in Visaly's browser and filling it in. It takes under a minute."); }
      if (a === "files") { await api(`/applications/${row.app_id}/reveal`, {}); toast("Your CV and cover letter are showing in their folder. Drag the CV onto the form."); }
      if (a === "answer") { await api("/run/answer", { app_id: row.app_id, answers }); toast("Answers saved. Visaly is sending it now."); }
      reload();
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(null); }
  };
  const label: Record<Action, string> = {
    posting: "Open the posting", answer: "Save and send", mail: "Open the email", own: row.tab?.state === "ready" ? "Open the filled form again" : "Open the filled form", files: `Show my CV in ${folderApp()}`,
    open: filling ? "Filling the form…" : row.tab ? "Go to the filled form" : "Open the filled form",
    retry: row.code === "confirm" ? "No, send it again" : row.code === "ready" || row.code === "stuck" ? "Send now" : "Let Visaly try again",
    sent: row.code === "confirm" ? "Yes, it was sent" : "I already sent it",
  };
  const answered = row.questions.some((q) => answers[q]?.trim());
  // only actions this page knows how to draw: a button never shows without its label
  const [first, ...rest] = row.actions.filter((a) => a in label);
  return (
    <li className={`card relative overflow-hidden p-5 pl-6 before:absolute before:inset-y-0 before:left-0 before:w-1 ${TONE.amber.edge}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <CodeChip code={row.code} view={view} />
        <div className="min-w-0 flex-1 truncate text-[14.5px]">{who(row)}</div>
        {row.at && <span className="text-xs text-faint">{ago(row.at)}</span>}
      </div>
      <h4 className="mt-3 text-[16px] font-semibold">{row.headline}</h4>
      <p className="mt-1 max-w-[70ch] text-[13.5px] leading-relaxed text-ink/75">{row.todo}</p>
      {row.tab && !filling && (row.tab.filled > 0 || row.tab.note) && (
        <p className="mt-2 max-w-[70ch] text-[13px] text-ink/75">
          {row.tab.filled > 0 ? (row.actions.includes("own")
            ? `In Visaly's browser, Visaly filled in ${row.tab.filled} fields${row.actions.includes("files") ? "" : " and attached your CV"}. Closed that tab? Open it again below.`
            : `In the open form, ${row.tab.filled} fields are filled in.`) : row.tab.note}
          {row.tab.missing.length > 0 && <> Left for you there: <span className="font-medium text-ink">{row.tab.missing.slice(0, 3).map((m) => m.replace(/^\*/, "")).join("; ")}{row.tab.missing.length > 3 ? ` and ${row.tab.missing.length - 3} more` : ""}</span>.</>}
        </p>
      )}
      {row.code === "answer" && row.questions.length > 0 && (
        <div className="mt-4 space-y-3">
          {row.questions.map((q) => (
            <label key={q} className="block">
              <span className="mb-1.5 block text-[13px] font-medium">{q.replace(/^\*|\*\s*$/g, "").trim()}</span>
              <textarea rows={2} value={answers[q] ?? ""} onChange={(e) => setAnswers({ ...answers, [q]: e.target.value })} placeholder="Your answer" className="input min-h-[44px] w-full" />
            </label>
          ))}
        </div>
      )}
      {row.answers.length > 0 && (
        <details className="group mt-4 rounded-2xl bg-teal-900/[.035] px-4 py-3">
          <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-2 text-[13px] font-semibold">
            <ListChecks className="size-4 text-teal-700" />{row.answers.length} answers worked out
            <span className="font-normal text-teal-700 group-open:hidden">Show them</span>
            <span className="hidden font-normal text-muted group-open:inline">Visaly writes these into the form for you. Copy is here if you want to paste one yourself.</span>
          </summary>
          <ul className="mt-2.5 divide-y divide-line">
            {row.answers.map((a) => (
              <li key={a.label} className="flex items-start gap-3 py-2">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs text-muted" title={a.label}>{a.label}</div>
                  <div className="mt-0.5 whitespace-pre-wrap break-words text-[13.5px] text-ink">{a.value}</div>
                </div>
                <button onClick={async () => { await navigator.clipboard.writeText(a.value); setCopied(a.label); }} className="btn btn-ghost h-8 shrink-0 px-2.5 text-xs" aria-label={`Copy the answer to ${a.label}`}>
                  {copied === a.label ? <Check className="size-3.5 text-emerald-600" /> : <Copy className="size-3.5" />}{copied === a.label ? "Copied" : "Copy"}
                </button>
              </li>
            ))}
          </ul>
        </details>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-2.5">
        {first && <button onClick={() => act(first)} disabled={!!busy || (first === "open" && filling) || (first === "answer" && !answered)} className="btn btn-primary h-10 px-4">
          {busy === first || (first === "open" && filling) ? <Loader2 className="size-4 animate-spin" /> : first === "retry" ? <RotateCw className="size-4" /> : first === "sent" ? <Check className="size-4" /> : <ExternalLink className="size-4" />}{label[first]}
        </button>}
        {rest.map((a) => (
          <button key={a} onClick={() => act(a)} disabled={!!busy || (a === "open" && filling)} className="btn btn-ghost h-10 px-3.5">
            {busy === a ? <Loader2 className="size-4 animate-spin" /> : a === "files" ? <FolderOpen className="size-4" /> : null}{label[a]}
          </button>
        ))}
        {row.code !== "confirm" && <button onClick={() => act("sent")} disabled={!!busy} className="h-10 rounded-xl px-2.5 text-[13px] font-medium text-muted hover:text-ink">I already sent it</button>}
        {(view.declines?.length ?? 0) > 0 && (
          <select value="" disabled={!!busy} aria-label={`Decline ${row.company}, ${row.title}`}
            onChange={async (e) => {
              const reason = e.target.value;
              if (!reason) return;
              try {
                await api(`/applications/${row.app_id}/decline`, { reason });
                toast(`Declined: ${view.declines!.find((d) => d.code === reason)?.label}. Visaly will not send it.`);
                reload();
              } catch (err) { toast((err as Error).message, "error"); }
            }}
            className="h-10 rounded-xl border border-line bg-transparent px-2.5 text-[13px] font-medium text-muted hover:text-ink">
            <option value="">Decline this job…</option>
            {view.declines!.map((d) => <option key={d.code} value={d.code}>{d.label}</option>)}
          </select>
        )}
        <span className="ml-auto"><Docs row={row} /></span>
      </div>
    </li>
  );
}

/** The Application desk: what Visaly is doing now, what waits for you, what was sent. */
export default function Desk() {
  const { data: view, reload } = useDesk(2000);
  const toast = useToast();
  const [allSent, setAllSent] = useState(false);
  if (!view) return <div className="grid h-64 place-items-center"><Loader2 className="size-5 animate-spin text-teal-600" /></div>;
  const { now, needs_you: needs, sent, skipped, run, counts } = view;
  const failed = view.failed ?? [];
  if (!run && !now.length && !needs.length && !sent.length && !failed.length) {
    return <Empty title="Nothing is being applied to yet">Pick a batch under Find jobs and press Apply. Each application then shows here, step by step.</Empty>;
  }
  const control = async (path: string) => { try { await api(path, {}); reload(); } catch (e) { toast((e as Error).message, "error"); } };
  const takeBack = async (row: SentRow) => {
    try { await api(`/applications/${row.app_id}/not-sent`, {}); toast(`${row.company} is back under Needs you.`); reload(); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const [current, ...queued] = now;
  const title = run?.batch ? `Batch ${run.batch}` : "Your applications";
  const retry = async (ids?: string[]) => {
    try {
      const out = await api<{ retried: number }>("/desk/retry-failed", ids ? { ids } : {});
      toast(`Trying again: ${out.retried} ${out.retried === 1 ? "job" : "jobs"}.`); reload();
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const state = failed.length && !now.length ? `${failed.length === 1 ? "One job" : `${failed.length} jobs`} failed on Visaly's side. The reason is below; try again once it is fixed.`
    : now.length ? `Visaly is working on ${now.length === 1 ? "one application" : `${now.length} applications`}.`
    : needs.length ? `Nothing is running. ${needs.length === 1 ? "One application waits" : `${needs.length} applications wait`} for you.`
    : "Nothing is running and nothing waits for you.";
  const legend: [Tone, string, number, string][] = [
    ["teal", "Working", counts.working, "#now"], ["amber", "Needs you", counts.needs_you, "#needs"],
    ["green", "Sent", counts.sent, "#sent"], ["grey", "Skipped", counts.skipped, "#skipped"],
    ...(failed.length ? [["red", "Failed", failed.length, "#failed"] as [Tone, string, number, string]] : []),
  ];
  const shown = allSent ? sent : sent.slice(0, 6);
  return (
    <div className="space-y-10">
      <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div>
          <h2 className="text-lg font-semibold tracking-[-0.01em]">{title}</h2>
          <p className="text-sm text-muted" aria-live="polite">{state}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <nav aria-label="Status codes" className="flex flex-wrap gap-1.5">
            {legend.map(([tone, label, count, href]) => (
              <a key={label} href={href} className={`inline-flex h-8 items-center gap-2 rounded-full px-3 text-[12.5px] font-semibold ring-1 ring-inset transition hover:brightness-95 ${TONE[tone].chip}`}>
                <span className={`size-2 rounded-full ${TONE[tone].dot}`} />{label}<span className="tabular-nums">{count}</span>
              </a>
            ))}
          </nav>
          {run?.status === "running" ? <button className="btn btn-ghost h-9" onClick={() => control("/run/stop")}><Pause className="size-4" />Stop</button>
            : run?.status === "waiting" || run?.status === "stopped" ? <button className="btn btn-ghost h-9" onClick={() => control("/run/resume")}><Play className="size-4" />Resume</button> : null}
        </div>
      </header>

      {failed.length > 0 && (
        <section id="failed" className="scroll-mt-6 rounded-2xl border border-rose-200 bg-rose-50/60 p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="flex items-center gap-2 font-semibold text-rose-900"><XCircle className="size-5" />Failed <span className="font-normal tabular-nums">{failed.length}</span></h3>
              <p className="mt-0.5 text-sm text-rose-900/80">A step of Visaly's own went wrong on these jobs: not a judgement on the job, and nothing was sent. They stay available for later batches.</p>
            </div>
            <button className="btn btn-primary h-9" onClick={() => retry()}><RotateCw className="size-4" />Try {failed.length === 1 ? "it" : `all ${failed.length}`} again</button>
          </div>
          <ul className="card mt-4 divide-y divide-line overflow-hidden">
            {failed.map((r, i) => (
              <li key={(r.vacancy_id ?? r.app_id ?? "") + i} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                <CodeChip code="failed" view={view} />
                <span className="min-w-0 flex-1 truncate text-sm">{who(r)}</span>
                {r.vacancy_id && <button className="btn btn-ghost h-8 px-2.5 text-xs" onClick={() => retry([r.vacancy_id!])}><RotateCw className="size-3.5" />Try again</button>}
                <span className="w-full text-[13px] text-rose-900/80">Failed while {STEP_NAME[r.step ?? "read"] ?? "preparing it"}: {r.reason}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <Band id="now" tone="teal" title="Working on now" count={now.length} hint="What Visaly is doing at this moment. Nothing here needs you.">
        {!current ? (
          <div className="card flex items-center gap-3 px-5 py-4 text-sm text-muted">
            <span className="size-2 rounded-full bg-teal-900/20" />
            Nothing is running right now.{needs.length === 0 && <> <Link to="/jobs" className="font-semibold text-teal-700 hover:underline">Pick the next batch</Link></>}
          </div>
        ) : (
          <div className="space-y-2.5">
            <article className={`card relative overflow-hidden p-5 pl-6 before:absolute before:inset-y-0 before:left-0 before:w-1 ${TONE.teal.edge}`}>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <CodeChip code={current.code} view={view} />
                <div className="min-w-0 flex-1 truncate text-[15px]">{who(current)}</div>
                {current.since && <span className="text-xs text-faint">started {ago(current.since)}</span>}
              </div>
              <div className="mt-4"><Steps view={view} row={current} /></div>
              <p className="mt-3.5 flex items-center gap-2 text-[13.5px] text-ink/80" aria-live="polite">
                <span className="relative flex size-2"><span className="absolute inset-0 animate-ping rounded-full bg-teal-400 motion-reduce:hidden" /><span className="relative size-2 rounded-full bg-teal-500" /></span>
                {current.progress || "Starting…"}
              </p>
            </article>
            {queued.length > 0 && (
              <ul className="card divide-y divide-line overflow-hidden">
                {queued.map((r, i) => (
                  <li key={(r.task_id ?? r.app_id ?? r.vacancy_id ?? "") + i} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-5 py-3">
                    <CodeChip code={r.code} view={view} />
                    <span className="min-w-0 flex-1 truncate text-sm">{who(r)}</span>
                    <span className="text-xs text-muted">{view.steps.find((s) => s.id === r.step)?.label}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </Band>

      <Band id="needs" tone="amber" title="Needs you" count={needs.length} hint="Each one says what to do and has one main button.">
        {needs.length === 0 ? (
          <div className="card flex items-center gap-3 px-5 py-4 text-sm text-muted"><Check className="size-4 text-emerald-600" />Nothing needs you.</div>
        ) : <>
          {byBatch(needs).map(([batch, rows]) => <BatchGroup key={batch ?? "earlier"} batch={batch} rows={rows} view={view} reload={reload} />)}
        </>}
      </Band>

      <Band id="sent" tone="green" title="Submitted" count={sent.length} hint="Confirmed by the employer's own page, or marked sent by you.">
        {sent.length === 0 ? (
          <div className="card px-5 py-4 text-sm text-muted">Nothing has been sent yet.</div>
        ) : (
          <>
            <ul className="card divide-y divide-line overflow-hidden">
              {shown.map((r) => (
                <li key={r.app_id} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-5 py-3.5">
                  <CodeChip code={r.code} view={view} />
                  <Link to={`/applications/${r.app_id}`} className="min-w-0 flex-1 truncate text-sm hover:underline">{who(r)}</Link>
                  {r.status !== "submitted" && <span className="rounded-full bg-sky-500/10 px-2 py-0.5 text-[11.5px] font-semibold text-sky-800">{statusLabel(r.status)}</span>}
                  {r.can_take_back && <button onClick={() => takeBack(r)} className="text-xs font-medium text-muted underline-offset-2 hover:text-ink hover:underline">It didn't go through</button>}
                  <span className="w-20 text-right text-xs text-faint">{ago(r.at)}</span>
                </li>
              ))}
            </ul>
            {sent.length > shown.length && <button onClick={() => setAllSent(true)} className="mt-2 text-[13px] font-semibold text-teal-700 hover:underline">Show all {sent.length}</button>}
          </>
        )}
      </Band>

      <div id="skipped" className="scroll-mt-6 space-y-3">
        {skipped.length > 0 && (
          <details className="group">
            <summary className="flex cursor-pointer list-none items-center gap-2.5 text-sm font-semibold text-ink/70"><span className={`size-2.5 rounded-full ${TONE.grey.dot}`} />Skipped <span className="font-normal tabular-nums text-muted">{skipped.length}</span><span className="font-normal text-teal-700 group-open:hidden">Show why</span></summary>
            <ul className="card mt-3 divide-y divide-line overflow-hidden">
              {skipped.map((r, i) => (
                <li key={(r.app_id ?? r.vacancy_id ?? "") + i} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-3">
                  <CodeChip code="skipped" view={view} />
                  <span className="min-w-0 flex-1 truncate text-sm">{who(r)}</span>
                  <span className="w-full text-[13px] text-muted sm:w-auto">{r.reason}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
        {view.log.length > 0 && (
          <details className="group">
            <summary className="cursor-pointer list-none text-sm font-semibold text-ink/70">Full log of this batch <span className="font-normal text-teal-700 group-open:hidden">Show</span></summary>
            <ol className="card scroll-thin mt-3 max-h-[420px] overflow-y-auto p-2">
              {view.log.map((l, i) => (
                <li key={i} className="flex gap-3 rounded-xl px-3 py-2 text-[13px]">
                  <span className="w-12 shrink-0 pt-px text-[11px] tabular-nums text-faint">{new Date(l.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                  <span className={`mt-1.5 size-1.5 shrink-0 rounded-full ${l.level === "done" ? "bg-emerald-500" : l.level === "warn" ? "bg-amber-500" : l.level === "error" ? "bg-rose-500" : "bg-teal-900/20"}`} />
                  <span className="text-ink/80">{l.text}</span>
                </li>
              ))}
            </ol>
          </details>
        )}
      </div>
    </div>
  );
}
