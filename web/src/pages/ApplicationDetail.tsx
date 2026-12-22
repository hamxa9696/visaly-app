import { DocLink } from "../docLink";
import {
  ArrowLeft, Check, ChevronDown, ExternalLink, FileText, Globe2, Pencil, PenLine, Scissors, ThumbsDown, Wand2,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, useApi } from "../api";
import SentView from "../components/SentView";
import { Spinner, StatusBadge, statusLabel, useToast } from "../components/ui";

type Letter = { folder: string; provider: string; model: string; seconds: number; passed: boolean; has_pdf: boolean };
type Detail = {
  id: string; state: string; park_reason: string | null; job_id: string; files: string[];
  job: { title: string; company: string; apply_url?: string; country?: string; city?: string; requirements?: string[] };
  outcomes: { status: string; at: string; reference: string | null }[]; letters: Letter[];
};
type Sentence = { text: string; para: string; name: string; source: string; feedback: { verdict: string; note: string } | null };

const ROLE: Record<string, string> = {
  need: "What the role is for", me: "My current role", proof: "Proof", meaning: "What it means for them",
  situation: "Story: the problem", action: "Story: what I did", result: "Story: what changed",
  results: "Commercial result", gap: "Honest gap", learning: "Closing the gap", early: "What I'd do early",
  theirs: "Their team", why: "Why this company",
};
const OUTCOMES = ["submitted", "acknowledged", "assessment", "interview", "offer", "rejected", "withdrawn"];

export default function ApplicationDetail() {
  const { id = "" } = useParams();
  const { data, loading, reload, error } = useApi<Detail>(`/applications/${id}`, 10000);
  const [letter, setLetter] = useState<string | null>(null);
  const toast = useToast();
  useEffect(() => { if (data?.letters.length && !letter) setLetter(data.letters[0].folder); }, [data]); // eslint-disable-line

  if (loading && !data) return <div className="grid h-64 place-items-center"><Spinner /></div>;
  if (!data) return <div className="card p-6 text-sm text-rose-600">{error ?? "Not found."}</div>;
  const status = data.outcomes.at(-1)?.status ?? data.state;

  async function write(preview: boolean) {
    await api(`/applications/${id}/write`, { preview });
    toast("Writing your CV and letter: about 2 minutes. You can keep working.");
  }
  async function apply() {
    try { await api(`/handoff/${id}/fill`, {}); toast("Opening the form in Visaly's browser, filled in. Check it and press Submit there."); }
    catch (e) { toast((e as Error).message, "error"); }
  }
  async function record(s: string) {
    try { await api(`/applications/${id}/outcome`, { status: s }); toast(`Marked as ${statusLabel(s)}`); reload(); }
    catch (e) { toast((e as Error).message, "error"); }
  }

  return (
    <div>
      <Link to="/applications" className="mb-4 inline-flex items-center gap-1.5 text-xs font-semibold text-muted hover:text-ink"><ArrowLeft className="size-3.5" />Applications</Link>
      <header className="card relative mb-5 overflow-hidden p-6">
        <div className="pointer-events-none absolute -right-16 -top-24 size-72 rounded-full bg-gradient-to-br from-emerald-200/60 via-teal-200/40 to-blue-300/50 blur-3xl" />
        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2"><StatusBadge status={status} />{data.park_reason && !data.park_reason.startsWith("DISMISSED") && <span className="text-xs text-amber-700">{data.park_reason.slice(0, 120)}</span>}</div>
            <h1 className="mt-2 text-2xl font-bold tracking-tight">{data.job.title}</h1>
            <p className="mt-0.5 text-sm text-muted">{data.job.company}{data.job.city ? ` · ${data.job.city}` : ""}{data.job.country ? `, ${data.job.country}` : ""}</p>
          </div>
          <div className="flex flex-wrap gap-2">
            {data.files.includes("cv.pdf") && <Link to={`/applications/${id}/edit`} className="btn btn-ghost"><Pencil className="size-4 text-teal" />Edit CV and letter</Link>}
            <button onClick={() => write(false)} className="btn btn-ghost"><Wand2 className="size-4 text-teal" />Write documents</button>
            <button onClick={apply} className="btn btn-primary"><Globe2 className="size-4" />Open the filled form</button>
            <OutcomeMenu onPick={record} />
          </div>
        </div>
        {data.job.requirements?.length ? (
          <div className="relative mt-4 flex flex-wrap gap-1.5">
            {data.job.requirements.slice(0, 12).map((r) => <span key={r} className="chip bg-white/80 text-muted ring-1 ring-inset ring-line">{r}</span>)}
          </div>
        ) : null}
      </header>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_280px]">
        <section className="min-w-0">
          <SentView appId={id} review={<>
            {data.letters.length > 1 && (
              <select value={letter ?? ""} onChange={(e) => setLetter(e.target.value)} className="input mb-3 h-8 w-auto text-xs">
                {data.letters.map((l) => <option key={l.folder} value={l.folder}>{l.folder.split("-").slice(-2).join(" ")} · {l.provider}{l.passed ? "" : " · has problems"}</option>)}
              </select>
            )}
            {letter ? <LetterView jobId={data.job_id} folder={letter} /> : (
              <div className="card p-8 text-center text-sm text-muted">No letter yet. <button onClick={() => write(false)} className="font-semibold text-teal-700 hover:underline">Write one now</button>.</div>
            )}
          </>} />
        </section>
        <aside className="space-y-4">
          <div className="card p-4">
            <div className="label mb-2">Documents</div>
            {data.files.length === 0 && !data.letters.some((l) => l.has_pdf) ? <p className="text-sm text-muted">Not written yet.</p> : (
              <ul className="space-y-1">
                {data.files.filter((f) => f.endsWith(".pdf") || f.endsWith(".docx")).map((f) => (
                  <li key={f}><DocLink appId={id} file={f} className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-canvas"><FileText className="size-4 text-teal" />{f}</DocLink></li>
                ))}
                {letter && data.letters.find((l) => l.folder === letter)?.has_pdf && <>
                  <li><a href={`/api/letterfile/${letter}/letter.pdf`} target="_blank" rel="noreferrer" className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-canvas"><FileText className="size-4 text-sky" />Draft letter (PDF)</a></li>
                  <li><a href={`/api/letterfile/${letter}/cv.pdf`} target="_blank" rel="noreferrer" className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-canvas"><FileText className="size-4 text-sky" />Draft CV (PDF)</a></li>
                </>}
              </ul>
            )}
          </div>
          <div className="card p-4">
            <div className="label mb-2">Timeline</div>
            {data.outcomes.length === 0 ? <p className="text-sm text-muted">Not sent yet.</p> : (
              <ol className="relative space-y-3 border-l border-line pl-4">
                {data.outcomes.map((o, i) => (
                  <li key={i} className="relative text-sm"><span className="absolute -left-[21px] top-1.5 size-2.5 rounded-full brand-gradient ring-4 ring-white" />
                    <div className="font-medium">{statusLabel(o.status)}</div><div className="text-xs text-faint">{new Date(o.at).toLocaleString()}</div></li>
                ))}
              </ol>
            )}
          </div>
          {data.job.apply_url && <a href={data.job.apply_url} target="_blank" rel="noreferrer" className="btn btn-quiet w-full"><ExternalLink className="size-4" />Open the posting</a>}
        </aside>
      </div>
    </div>
  );
}

function OutcomeMenu({ onPick }: { onPick: (s: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button onClick={() => setOpen((o) => !o)} className="btn btn-ghost">Update status<ChevronDown className="size-4" /></button>
      {open && <div className="fade-in absolute right-0 z-20 mt-1 w-44 rounded-xl border border-line bg-white p-1 shadow-xl">
        {OUTCOMES.map((o) => <button key={o} onClick={() => { setOpen(false); onPick(o); }} className="block w-full rounded-lg px-3 py-1.5 text-left text-sm hover:bg-canvas">{statusLabel(o)}</button>)}
      </div>}
    </div>
  );
}

function LetterView({ jobId, folder }: { jobId: string; folder: string }) {
  const { data, loading, reload } = useApi<{ paragraphs: Sentence[][]; problems: string[]; style: string[]; seconds: number; provider: string }>(`/letters/${jobId}/${folder}`);
  if (loading && !data) return <div className="card grid h-48 place-items-center"><Spinner /></div>;
  if (!data) return null;
  const all = data.paragraphs.flat();
  const reviewed = all.filter((s) => s.feedback).length;
  return (
    <div className="card overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 border-b border-line bg-gradient-to-r from-emerald-50/60 to-blue-50/60 px-5 py-3 text-xs">
        <span className="font-semibold text-ink">{reviewed}/{all.length} reviewed</span>
        <div className="h-1.5 w-28 overflow-hidden rounded-full bg-white"><div className="h-full brand-gradient transition-all" style={{ width: `${(reviewed / Math.max(all.length, 1)) * 100}%` }} /></div>
        <span className="text-muted">Your verdicts teach Visaly how you write. “Keep” and “Edit” become approved examples.</span>
        {data.problems.length > 0 && <span className="text-rose-600">Checks: {data.problems.join("; ").slice(0, 120)}</span>}
      </div>
      <div className="space-y-5 p-5">
        {data.paragraphs.map((para, i) => (
          <div key={i} className="space-y-1.5">
            {para.map((s, j) => <SentenceRow key={j} s={s} jobId={jobId} folder={folder} onSaved={reload} />)}
          </div>
        ))}
      </div>
    </div>
  );
}

function SentenceRow({ s, jobId, folder, onSaved }: { s: Sentence; jobId: string; folder: string; onSaved: () => void }) {
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState(s.feedback?.note || s.text);
  const [reason, setReason] = useState(false);
  const toast = useToast();
  const v = s.feedback?.verdict;
  async function give(verdict: string, text?: string) {
    await api("/feedback", { job_id: jobId, folder, para: s.para, name: s.name, text: s.text, verdict, note: text ?? "" });
    setEditing(false); setReason(false); onSaved();
    toast(verdict === "keep" ? "Kept as an approved sentence" : verdict === "edit" ? "Your version is saved" : "Noted");
  }
  const tone = v === "keep" ? "border-emerald-300 bg-emerald-50/50" : v === "edit" ? "border-sky-300 bg-sky-50/50" : v === "cut" || v === "no" ? "border-rose-200 bg-rose-50/40" : "border-transparent hover:border-line hover:bg-canvas/60";
  return (
    <div className={`group rounded-xl border px-3 py-2 transition ${tone}`}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="mb-0.5 flex items-center gap-2 text-[10.5px] font-semibold uppercase tracking-wider text-faint">
            {ROLE[s.name] ?? "Sentence"}{s.source === "backup" && <span className="rounded bg-amber-100 px-1 normal-case tracking-normal text-amber-700">backup line</span>}
          </div>
          <p className={`text-[14px] leading-relaxed ${v === "cut" ? "text-faint line-through" : ""}`}>{v === "edit" && s.feedback?.note ? s.feedback.note : s.text}</p>
          {v === "no" && s.feedback?.note && <p className="mt-1 text-xs text-rose-600">Why: {s.feedback.note}</p>}
        </div>
        <div className={`flex shrink-0 gap-0.5 transition ${v ? "" : "opacity-40 group-hover:opacity-100"}`}>
          <IconBtn on={v === "keep"} title="Keep" onClick={() => give("keep")}><Check className="size-3.5" /></IconBtn>
          <IconBtn on={v === "edit"} title="Edit" onClick={() => setEditing((e) => !e)}><Pencil className="size-3.5" /></IconBtn>
          <IconBtn on={v === "no"} title="Not right" onClick={() => setReason((r) => !r)}><ThumbsDown className="size-3.5" /></IconBtn>
          <IconBtn on={v === "cut"} title="Cut" onClick={() => give("cut")}><Scissors className="size-3.5" /></IconBtn>
        </div>
      </div>
      {editing && <div className="fade-in mt-2 flex gap-2"><textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} className="input h-auto py-2" />
        <button onClick={() => give("edit", note)} className="btn btn-primary self-end"><PenLine className="size-4" />Save</button></div>}
      {reason && <ReasonBox onSave={(r) => give("no", r)} />}
    </div>
  );
}

function ReasonBox({ onSave }: { onSave: (r: string) => void }) {
  const [r, setR] = useState("");
  const quick = ["Too generic", "Not how I'd say it", "Wrong emphasis", "Repeats an earlier point"];
  return (
    <div className="fade-in mt-2">
      <div className="mb-2 flex flex-wrap gap-1.5">{quick.map((q) => <button key={q} onClick={() => onSave(q)} className="rounded-full border border-line bg-white px-2.5 py-1 text-xs hover:border-rose-300">{q}</button>)}</div>
      <div className="flex gap-2"><input value={r} onChange={(e) => setR(e.target.value)} placeholder="Or say why…" className="input h-9" /><button onClick={() => onSave(r)} className="btn btn-ghost">Save</button></div>
    </div>
  );
}

function IconBtn({ on, title, onClick, children }: { on: boolean; title: string; onClick: () => void; children: React.ReactNode }) {
  return <button title={title} aria-label={title} onClick={onClick} className={`grid size-7 place-items-center rounded-lg transition ${on ? "bg-deep text-white" : "text-muted hover:bg-white hover:text-ink hover:shadow-sm"}`}>{children}</button>;
}
