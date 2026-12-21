import { ArrowRight, CalendarCheck, CircleSlash, ClipboardCheck, Inbox, MailCheck, PartyPopper } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ago, api, useApi } from "../api";
import { CountUp, Rise, Stagger } from "../components/motion";
import { Empty, PageHeader, Spinner, flag, useToast } from "../components/ui";

type Step = { status: string; at: string; note: string | null };
type Reply = { application_id: string; title: string; company: string; status: string; updated_at: string | null; country: string | null; timeline: Step[] };
type Kind = "offer" | "interview" | "assessment" | "acknowledged" | "rejected";
type Mailbox = { connected: boolean; via: "mailapp" | "imap" | null; checked_at: string | null; error: string | null; in_inbox: number | null; recorded: number; address?: string; keychain?: string | null; system?: "mac" | "windows" | "other"; mailapp?: boolean };
type Unclear = { application_id: string; sender: string; subject: string; received_at: string | null; company: string | null; title: string | null };
type Data = { groups: Record<Kind, Reply[]>; waiting: Reply[]; mailbox: Mailbox; unclear: Unclear[] };

const KINDS: { key: Kind; title: string; sub: string; icon: typeof Inbox; tone: string; glow: string }[] = [
  { key: "offer", title: "Offers", sub: "An employer wants to hire you.", icon: PartyPopper, tone: "text-emerald-700 bg-emerald-50", glow: "16 185 129" },
  { key: "interview", title: "Interview calls", sub: "An employer asked to talk to you.", icon: CalendarCheck, tone: "text-teal-700 bg-teal-50", glow: "20 184 166" },
  { key: "assessment", title: "Tests and tasks", sub: "An employer sent a test, task or form to complete.", icon: ClipboardCheck, tone: "text-sky-700 bg-sky-50", glow: "14 165 233" },
  { key: "acknowledged", title: "Received", sub: "The employer confirmed they have your application.", icon: MailCheck, tone: "text-slate-700 bg-slate-100", glow: "100 116 139" },
  { key: "rejected", title: "Not this time", sub: "The employer turned the application down.", icon: CircleSlash, tone: "text-rose-700 bg-rose-50", glow: "244 63 94" },
];
const STEP_LABEL: Record<string, string> = {
  submitted: "Application sent", acknowledged: "Employer confirmed receipt", assessment: "Test or task received",
  interview: "Interview call", offer: "Offer", rejected: "Turned down", withdrawn: "Withdrawn",
};
const NEXT: { status: string; label: string }[] = [
  { status: "acknowledged", label: "They confirmed receipt" }, { status: "assessment", label: "They sent a test" },
  { status: "interview", label: "They called me for interview" }, { status: "offer", label: "They made an offer" },
  { status: "rejected", label: "They turned it down" },
];

function Card({ reply, glow, reload, waiting = false }: { reply: Reply; glow: string; reload: () => void; waiting?: boolean }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const record = async (status: string, label: string) => {
    try { await api(`/applications/${reply.application_id}/outcome`, { status }); toast(`Recorded: ${label.toLowerCase()}`); setOpen(false); reload(); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  return (
    <Rise as="li" className="job-card !rounded-[18px] p-4">
      <div style={{ "--glow": glow } as React.CSSProperties} className="flex items-start gap-3.5">
        <div className="job-mark grid size-10 shrink-0 place-items-center rounded-xl text-[14px] font-semibold text-ink/80">{reply.company[0]}</div>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="truncate text-[15px] font-semibold">{reply.company}</div>
              <div className="truncate text-[13.5px] text-ink/80">{reply.title} {reply.country && <span aria-hidden>{flag(reply.country)}</span>}</div>
            </div>
            <span className="shrink-0 text-xs text-faint">{ago(reply.updated_at)}</span>
          </div>
          <ol className="mt-3 space-y-1.5 border-l border-teal-900/10 pl-4">
            {reply.timeline.map((s, i) => (
              <li key={i} className="relative text-[13px]">
                <span className={`absolute -left-[21px] top-1.5 size-2 rounded-full ${i === reply.timeline.length - 1 ? "bg-teal-500" : "bg-teal-900/20"}`} />
                <span className="font-medium">{STEP_LABEL[s.status] ?? s.status}</span>
                <span className="text-faint"> · {new Date(s.at).toLocaleDateString([], { day: "numeric", month: "short" })}</span>
                {s.note && s.status !== "submitted" && <p className="mt-0.5 text-muted">{s.note}</p>}
              </li>
            ))}
          </ol>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Link to={`/applications/${reply.application_id}`} className="btn btn-ghost h-8">What was sent<ArrowRight className="size-3.5" /></Link>
            <button onClick={() => setOpen((o) => !o)} className="text-xs text-muted underline-offset-2 hover:text-ink hover:underline" aria-expanded={open}>{waiting ? "Got an answer another way?" : "Not right? Change it"}</button>
          </div>
          {open && (
            <div className="mt-2 flex flex-wrap gap-2">
              {NEXT.filter((n) => n.status !== reply.status).map((n) => (
                <button key={n.status} onClick={() => record(n.status, n.label)} className="chip cursor-pointer bg-white/80 px-3 py-1.5 text-[12.5px] ring-1 ring-inset ring-black/[.06] hover:bg-white">{n.label}</button>
              ))}
            </div>
          )}
        </div>
      </div>
    </Rise>
  );
}

/** Where replies come from, when the inbox was last read, and a button to read it now. */
function MailBar({ box, reload }: { box: Mailbox; reload: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setBusy(true);
    try {
      const out = await api<{ result: { status: string; error?: string; recorded?: unknown[]; fetched?: number } }>("/replies/check", {});
      if (out.result.status === "error") toast(out.result.error ?? "The inbox could not be read", "error");
      else toast(`Read ${out.result.fetched ?? 0} new emails, ${out.result.recorded?.length ?? 0} replies recorded`);
      reload();
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };
  const empty = box.connected && !box.error && box.in_inbox === 0;
  const tone = box.error || empty ? "bg-amber-50 ring-amber-200/70" : "bg-white/60 ring-black/[.05]";
  return (
    <div className={`mb-6 flex flex-wrap items-center gap-3 rounded-2xl px-4 py-3 text-sm ring-1 ring-inset ${tone}`} aria-live="polite">
      <MailCheck className="size-4 shrink-0 text-teal-700" />
      <p className="min-w-[220px] flex-1 text-ink/80">
        {box.error ? `Visaly could not read your inbox: ${box.error.replace(/^MAIL_APP:\s*/, "")}`
          : box.mailapp === false && box.via !== "imap" ? "Visaly reads replies straight from your mailbox once you store an app password for it (steps below). Until then, paste an employer's email below."
          : empty ? "The Mail app on this Mac shows an empty inbox, so there is nothing to read yet. Open Mail and let your email account finish signing in and downloading."
          : box.checked_at ? `Replies are read from your ${box.via === "imap" ? "mailbox" : "Mail inbox"} automatically, every 30 minutes. Last read ${ago(box.checked_at)}.`
          : "Replies are read from your Mail inbox automatically, every 30 minutes. It has not been read yet."}
      </p>
      <button onClick={check} disabled={busy} className="btn btn-ghost h-9">{busy ? "Reading…" : "Read inbox now"}</button>
      {box.via !== "imap" && box.keychain && (
        <details className="w-full text-ink/80" open={box.mailapp === false}>
          <summary className="cursor-pointer font-medium text-teal-800">{box.mailapp === false ? "Read your mailbox directly" : "Read Gmail directly instead (faster and more reliable)"}</summary>
          <ol className="mt-2 list-decimal space-y-1 pl-5">
            <li>In your Google Account, open Security, turn on 2-Step Verification if it is off, then open App passwords and create one named Visaly. (Outlook, iCloud and Yahoo offer app passwords too.)</li>
            {box.system === "windows" ? (
              <li>Open PowerShell (press the Windows key, type PowerShell, press Enter), paste this line and press Enter. When it asks for a password, paste the app password (it is stored in Windows Credential Manager; Visaly never sees it):
                <code className="mt-1 block select-all break-all rounded-lg bg-black/[.04] px-2 py-1 text-xs">{box.keychain}</code></li>
            ) : (
            <li>Open Terminal, paste this line and press Return. When it asks for a password, paste the app password (it is stored in your Mac's Keychain; Visaly never sees it):
              <code className="mt-1 block select-all break-all rounded-lg bg-black/[.04] px-2 py-1 text-xs">{box.keychain}</code></li>
            )}
            <li>Press Read inbox now. Visaly then reads {box.address} directly, without changing anything in it.</li>
          </ol>
        </details>
      )}
    </div>
  );
}

/** An employer's email pasted by the candidate: matched to its application and recorded. */
function PasteReply({ reload }: { reload: () => void }) {
  const toast = useToast();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState<null | { choose?: { application_id: string; company: string; title: string }[]; application_id?: string; company?: string }>(null);
  const [chosen, setChosen] = useState("");
  type Out = { status: string; company?: string; read_as?: string; already?: string; application_id?: string; choose?: { application_id: string; company: string; title: string }[] };
  const send = async (status?: string) => {
    setBusy(true);
    try {
      const out = await api<Out>("/replies/paste", { text, application_id: chosen || ask?.application_id || undefined, status });
      if (out.status === "recorded") { toast(`Recorded for ${out.company}: ${out.read_as}`); setText(""); setAsk(null); setChosen(""); reload(); }
      else if (out.status === "unchanged") { toast(`${out.company} is already recorded as ${out.already}`); setAsk(null); }
      else if (out.status === "unclear") setAsk({ application_id: out.application_id, company: out.company });
      else setAsk({ choose: out.choose });
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };
  return (
    <details className="card mb-8 p-4">
      <summary className="cursor-pointer font-semibold">Paste an email from an employer</summary>
      <p className="mt-1 text-sm text-muted">For a reply Visaly has not picked up: paste its subject and words, and it is logged on its application.</p>
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={6} className="input mt-3 w-full" placeholder="Subject line, then the email…" />
      {ask?.choose && (
        <label className="mt-3 block text-sm">Which application is it about?
          <select value={chosen} onChange={(e) => setChosen(e.target.value)} className="input mt-1 w-full">
            <option value="">Choose…</option>
            {ask.choose.map((a) => <option key={a.application_id} value={a.application_id}>{a.company} · {a.title}</option>)}
          </select>
        </label>
      )}
      {ask?.application_id && !ask.choose && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <span>What does {ask.company}'s email say?</span>
          {[["rejected", "Not selected"], ["interview", "Interview"], ["assessment", "Test"], ["offer", "Offer"], ["acknowledged", "Received it"]].map(([s, l]) => (
            <button key={s} onClick={() => send(s)} disabled={busy} className="btn btn-ghost h-8">{l}</button>
          ))}
        </div>
      )}
      <button onClick={() => send()} disabled={busy || text.trim().length < 20 || (!!ask?.choose && !chosen)} className="btn btn-primary mt-3 h-9">{busy ? "Reading…" : "Log this reply"}</button>
    </details>
  );
}

export default function Replies() {
  const { data, loading, reload } = useApi<Data>("/replies", 15000);
  if (loading && !data) return <div className="grid h-64 place-items-center"><Spinner /></div>;
  if (!data) return null;
  const answered = KINDS.reduce((n, k) => n + data.groups[k.key].length, 0);
  return (
    <div className="max-w-4xl">
      <PageHeader title="Replies" sub="What employers answered, read from your inbox: interview calls, tests, offers and rejections, each with its steps." />
      <Stagger className="mb-7 grid grid-cols-2 gap-3 sm:grid-cols-5">
        {KINDS.map((k) => (
          <Rise key={k.key} className="card p-4">
            <a href={`#${k.key}`} className="block">
              <span className={`grid size-8 place-items-center rounded-xl ${k.tone}`}><k.icon className="size-4" /></span>
              <div className="mt-3 text-2xl font-semibold"><CountUp value={data.groups[k.key].length} /></div>
              <div className="text-xs text-muted">{k.title}</div>
            </a>
          </Rise>
        ))}
      </Stagger>
      <MailBar box={data.mailbox} reload={reload} />
      <PasteReply reload={reload} />
      {data.unclear.length > 0 && (
        <section className="mb-8">
          <h2 className="font-semibold">Emails to read yourself <span className="font-normal text-muted">{data.unclear.length}</span></h2>
          <p className="mb-3 text-sm text-muted">These came from an employer you applied to, but Visaly could not tell what they mean.</p>
          <ul className="card divide-y divide-line">
            {data.unclear.map((u, i) => (
              <li key={i} className="flex items-center gap-3 px-4 py-3 text-sm">
                <div className="min-w-0 flex-1"><div className="truncate font-medium">{u.subject || "No subject"}</div><div className="truncate text-xs text-muted">{u.company} · from {u.sender}{u.received_at ? ` · ${ago(u.received_at)}` : ""}</div></div>
                <Link to={`/applications/${u.application_id}`} className="btn btn-ghost h-8 shrink-0">Application</Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      {answered === 0 && <Empty title="No replies yet">{data.waiting.length ? `${data.waiting.length} sent ${data.waiting.length === 1 ? "application is" : "applications are"} waiting for an answer. Employers usually take one to three weeks.` : "Replies show here once you have sent applications."}</Empty>}
      {KINDS.map((k) => data.groups[k.key].length > 0 && (
        <section key={k.key} id={k.key} className="mb-8 scroll-mt-6">
          <h2 className="flex items-center gap-2 font-semibold"><k.icon className="size-4" />{k.title} <span className="font-normal text-muted">{data.groups[k.key].length}</span></h2>
          <p className="mb-3 text-sm text-muted">{k.sub}</p>
          <Stagger className="space-y-3"><ul className="space-y-3">{data.groups[k.key].map((r) => <Card key={r.application_id} reply={r} glow={k.glow} reload={reload} />)}</ul></Stagger>
        </section>
      ))}
      {data.waiting.length > 0 && (
        <section id="waiting" className="mb-8 scroll-mt-6">
          <h2 className="flex items-center gap-2 font-semibold"><Inbox className="size-4" />Waiting for an answer <span className="font-normal text-muted">{data.waiting.length}</span></h2>
          <p className="mb-3 text-sm text-muted">Sent, and nothing back yet.</p>
          <Stagger><ul className="space-y-3">{data.waiting.map((r) => <Card key={r.application_id} reply={r} glow="100 116 139" reload={reload} waiting />)}</ul></Stagger>
        </section>
      )}
    </div>
  );
}
