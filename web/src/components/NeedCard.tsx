import { AlertTriangle, Bell, Mail, Check, ExternalLink, FileWarning, HelpCircle, KeyRound, Link2Off, PenLine, RotateCw, Search as SearchIcon, Send, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ago, api } from "../api";
import type { Need } from "../queue";
import { folderApp, type MailResult, composeNotice, draftsNotice, mailOpened, useNotice, useToast } from "./ui";

const ICON: Record<Need["type"], typeof Bell> = {
  robot: ShieldAlert, signin: KeyRound, question: HelpCircle, link: Link2Off, form: FileWarning,
  check: SearchIcon, error: AlertTriangle, prep: PenLine, email: Mail,
};
// "posting" comes from the job boards' cards (Job Bank, EURES): the server sends it though
// Need's type does not name it, and a button without a label was drawn empty and did nothing
type Act = Need["actions"][number] | "posting";
const LABEL: Record<Act, string> = { open: "Open the filled form", own: "Open the filled form", files: "Show my CV in its folder", sent: "I sent it", retry: "Try again", review: "Open application", answer: "Save and send", mail: "Open the email", posting: "Open the posting" };
const clean = (q: string) => q.replace(/\*\s*$/, "").trim();

/** A job that stopped for the candidate: what happened, the steps, and the buttons to finish. */
export default function NeedCard({ need, reload, compact = false }: { need: Need; reload: () => void; compact?: boolean }) {
  const navigate = useNavigate();
  const toast = useToast();
  const notice = useNotice();
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const Icon = ICON[need.type] ?? AlertTriangle;
  const questions = need.questions ?? [];
  const act = async (a: Act) => {
    setBusy(true);
    try {
      if (a === "posting") {
        try { await api(`/applications/${need.application_id}/posting`, {}); toast("The posting is open in Visaly's browser."); }
        catch (e) { if (need.url) window.open(need.url, "_blank", "noopener"); toast(`${(e as Error).message} It opened in your usual browser instead.`, "error"); }
        return;
      }
      if (a === "open" || a === "own") { await api(`/handoff/${need.application_id}/fill`, {}); toast("Opening the form in Visaly's browser, filled in"); reload(); return; }
      if (a === "files") { await api(`/applications/${need.application_id}/reveal`, {}); toast(`Your CV and cover letter are showing in ${folderApp()}.`); return; }
      if (a === "review") { navigate(`/applications/${need.application_id}`); return; }
      if (a === "retry") { await api(`/queue/${need.application_id}/retry`, {}); toast("Sending again"); }
      if (a === "sent") { await api(`/applications/${need.application_id}/outcome`, { status: "submitted" }); toast("Marked as sent"); }
      if (a === "mail") { const r = await api<MailResult>("/run/mail", { app_id: need.application_id }); if (r.opened === "drafts") notice(draftsNotice(r)); else if (r.opened === "compose") notice(composeNotice(r)); else toast(mailOpened(r.opened)); return; }
      if (a === "answer") { await api("/run/answer", { app_id: need.application_id, answers }); toast("Answers saved. Sending again."); }
      reload();
    } catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  };
  // only actions this card knows how to draw
  const actions = (need.actions as Act[]).filter((a) => a in LABEL && (a !== "answer" || questions.length));
  const answered = questions.some((q) => answers[q]?.trim());
  return (
    <article className={`card attention relative overflow-hidden ${compact ? "p-4" : "p-5"}`}>
      <div className="flex items-start gap-4">
        <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-amber-400/15 text-amber-600 ring-1 ring-inset ring-amber-500/20"><Icon className="size-[18px]" /></span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <h3 className="text-[15px] font-semibold">{need.title}</h3>
            {need.at && <span className="text-xs text-faint">{ago(need.at)}</span>}
          </div>
          {!compact && <p className="mt-0.5 truncate text-sm text-muted">{need.company} · {need.job_title ?? ""}</p>}
          {questions.length > 0 && (
            <div className="mt-4 space-y-3">
              {questions.map((q) => (
                <label key={q} className="block">
                  <span className="text-sm text-ink/80">{clean(q)}</span>
                  <textarea rows={clean(q).length > 80 ? 3 : 1} value={answers[q] ?? ""} onChange={(e) => setAnswers((a) => ({ ...a, [q]: e.target.value }))}
                    className="input mt-1.5 h-auto min-h-10 resize-y py-2" placeholder="Your answer" />
                </label>
              ))}
            </div>
          )}
          {questions.length === 0 && (
            <ol className="mt-4 space-y-2">
              {need.steps.map((s, i) => (
                <li key={i} className="flex gap-3 text-sm text-ink/80">
                  <span className="mt-px grid size-5 shrink-0 place-items-center rounded-full bg-white/80 text-[11px] font-semibold text-teal-700 ring-1 ring-inset ring-black/5">{i + 1}</span>{s}
                </li>
              ))}
            </ol>
          )}
          {need.form && need.actions.includes("open") && (
            <p className="mt-3 text-xs text-muted">Form type: {need.form.name}. Expect {need.form.shape}.{need.form.handling === "account" ? " It needs your own account at this employer." : ""}</p>
          )}
          {need.tab && need.actions.includes("open") && (
            <div className="mt-4 rounded-2xl bg-white/60 px-4 py-3 text-sm ring-1 ring-inset ring-black/[.05]" role="status">
              <div className="font-medium">
                {need.tab.state === "opening" ? "Opening the form in a tab and filling it in…"
                  : need.tab.state === "ready" ? `Waiting in a tab${need.tab.filled ? `, ${need.tab.filled} fields filled in` : ""}`
                  : need.tab.state === "closed" ? "The tab was closed. Press Go to the filled tab to open it again."
                  : need.tab.note}
              </div>
              {need.tab.state === "ready" && (need.tab.missing.length > 0
                ? <div className="mt-1 text-ink/75">Only you can fill: {need.tab.missing.slice(0, 6).map(clean).join("; ")}{need.tab.missing.length > 6 ? ` and ${need.tab.missing.length - 6} more` : ""}. Then press Submit.</div>
                : <div className="mt-1 text-ink/75">{need.tab.filled ? "Nothing is missing. Check it and press Submit." : need.tab.note}</div>)}
            </div>
          )}
          {need.email && (
            <div className="mt-4 rounded-2xl bg-white/60 p-4 text-sm ring-1 ring-inset ring-black/[.05]">
              <div className="text-xs text-muted">To {need.email.to}</div>
              <div className="mt-0.5 font-medium">{need.email.subject}</div>
              <p className="mt-2 max-h-48 overflow-auto whitespace-pre-line text-ink/80">{need.email.body}</p>
              <div className="mt-2 text-xs text-muted">Attached: CV and cover letter{need.email.include ? ` · The employer asks for: ${need.email.include}` : ""}</div>
            </div>
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            {actions.map((a, i) => (
              <button key={a} disabled={busy || (a === "answer" && !answered)} onClick={() => act(a)} className={`btn h-8 ${i === 0 ? "btn-primary" : "btn-ghost"}`}>
                {a === "open" && <ExternalLink className="size-3.5" />}{a === "sent" && <Check className="size-3.5" />}{a === "retry" && <RotateCw className="size-3.5" />}{a === "answer" && <Send className="size-3.5" />}{a === "mail" && <Mail className="size-3.5" />}
                {LABEL[a]}
              </button>
            ))}
          </div>
        </div>
      </div>
    </article>
  );
}
