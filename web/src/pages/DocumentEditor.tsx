import { diffWords } from "diff";
import { ArrowLeft, Check, FileText, Lock, PenLine, RotateCcw, Sparkles, Undo2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api, useApi } from "../api";
import { Spinner, useToast } from "../components/ui";

type Block = { i: number; type: string; text: string; editable: boolean };
type Learned = { part: string; note: string; before: string; after: string; company?: string; at?: string };
type Doc = { editable: boolean; why: string | null; can_undo: boolean; cv: Block[]; letter: Block[]; learned: Learned[] };
type Kind = "cv" | "letter";
type Picked = { index: number; start: number; end: number };
type Fact = { type: string; text: string };
type Proposal = { selected: string; replacement: string; text: string; instruction: string; fact?: Fact | null };

const FACT_KIND: Record<string, string> = {
  achievement: "a result or figure", project: "a project", duty: "something you did", role: "a role",
  certification: "a qualification", education: "education", tool: "a tool", language: "a language",
  award: "an award", promotion: "a promotion", volunteer: "volunteering", initiative: "an initiative",
};
const ASKS = ["Shorter", "More specific", "Use a figure from my experience", "Plainer words", "More hands-on wording", "More senior tone"];

/** Where a selection starts and ends inside one part, in characters of its text. */
function offsets(el: HTMLElement, range: Range): [number, number] {
  const before = document.createRange();
  before.selectNodeContents(el);
  before.setEnd(range.startContainer, range.startOffset);
  const start = before.toString().length;
  return [start, start + range.toString().length];
}

/** The CV or letter in the browser: select words, say what to change, keep what you like. */
export default function DocumentEditor() {
  const { id = "" } = useParams();
  const { data: doc, setData, error } = useApi<Doc>(`/applications/${id}/editor`);
  const { data: app } = useApi<{ job: { title: string; company: string } }>(`/applications/${id}`);
  const [params] = useSearchParams();
  const [kind, setKind] = useState<Kind>(params.get("doc") === "letter" ? "letter" : "cv");
  const [picked, setPicked] = useState<Picked | null>(null);
  const [version, setVersion] = useState(Date.now());
  const toast = useToast();

  useEffect(() => { setPicked(null); }, [kind]);

  // a selection made with the mouse or keyboard inside one editable part
  useEffect(() => {
    function read() {
      const sel = window.getSelection();
      if (!doc?.editable || !sel || sel.rangeCount === 0 || sel.isCollapsed) return;
      const range = sel.getRangeAt(0);
      const startEl = (range.startContainer.parentElement)?.closest<HTMLElement>("[data-part]");
      const endEl = (range.endContainer.parentElement)?.closest<HTMLElement>("[data-part]");
      if (!startEl) return;
      if (startEl !== endEl) { toast("Select words in one part at a time.", "error"); return; }
      const [start, end] = offsets(startEl, range);
      if (end > start) setPicked({ index: Number(startEl.dataset.part), start, end });
    }
    document.addEventListener("mouseup", read);
    document.addEventListener("keyup", read);
    return () => { document.removeEventListener("mouseup", read); document.removeEventListener("keyup", read); };
  }, [doc?.editable]); // eslint-disable-line

  if (!doc) return error ? <div className="card p-6 text-sm text-rose-600">{error}</div> : <div className="grid h-64 place-items-center"><Spinner /></div>;
  const blocks = doc[kind];

  function saved(next: Doc, message: string) {
    setData(next); setPicked(null); setVersion(Date.now()); window.getSelection()?.removeAllRanges(); toast(message);
  }
  async function undo() {
    try { saved(await api<Doc>(`/applications/${id}/editor/undo`, {}), "Put back as it was."); }
    catch (e) { toast((e as Error).message, "error"); }
  }

  return (
    <div>
      <Link to={`/applications/${id}`} className="mb-4 inline-flex items-center gap-1.5 text-xs font-semibold text-muted hover:text-ink"><ArrowLeft className="size-3.5" />Back to the application</Link>
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Edit your CV and letter</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted">{app ? <>For {app.job.title} at {app.job.company}. </> : null}Select any words, say what to change, and keep the version you like. Visaly writes your next CVs and letters the same way.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div role="tablist" aria-label="Document" className="inline-flex rounded-xl bg-canvas p-1 ring-1 ring-inset ring-line">
            {(["cv", "letter"] as Kind[]).map((k) => (
              <button key={k} role="tab" aria-selected={kind === k} onClick={() => setKind(k)}
                className={`rounded-lg px-4 py-1.5 text-sm font-semibold transition ${kind === k ? "bg-white text-teal-800 shadow-sm ring-1 ring-inset ring-teal-500/40" : "text-muted hover:text-ink"}`}>
                {k === "cv" ? "CV" : "Cover letter"}</button>
            ))}
          </div>
          <button onClick={undo} disabled={!doc.can_undo} className="btn btn-ghost disabled:opacity-40"><Undo2 className="size-4" />Undo last change</button>
          <a href={`/api/files/${id}/${kind}.pdf?v=${version}`} target="_blank" rel="noreferrer" className="btn btn-quiet"><FileText className="size-4" />Open the PDF</a>
        </div>
      </div>

      {!doc.editable && doc.why && (
        <div className="mb-4 flex items-center gap-2 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800 ring-1 ring-inset ring-amber-200"><Lock className="size-4 shrink-0" />{doc.why}</div>
      )}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
        <article aria-label={kind === "cv" ? "Your CV" : "Your cover letter"}
          className="mx-auto w-full max-w-[760px] rounded-sm bg-white px-8 py-10 text-[14px] leading-relaxed text-ink shadow-[0_1px_3px_rgba(15,23,42,.08),0_12px_32px_-12px_rgba(15,23,42,.18)] ring-1 ring-line sm:px-14">
          {blocks.map((b) => (
            <Part key={`${kind}-${b.i}`} block={b} kind={kind} appId={id} editable={doc.editable && b.editable}
              picked={picked?.index === b.i ? picked : null}
              onPickAll={() => setPicked({ index: b.i, start: 0, end: b.text.length })}
              onClose={() => { setPicked(null); window.getSelection()?.removeAllRanges(); }}
              onSaved={(next) => saved(next, "Saved. The PDF and Word files are updated.")} />
          ))}
        </article>
        <aside className="space-y-4">
          <div className="card p-4">
            <div className="label mb-2">How it works</div>
            <ol className="list-decimal space-y-1.5 pl-4 text-sm text-muted">
              <li>Select words in the {kind === "cv" ? "CV" : "letter"}, or click a part's pencil.</li>
              <li>Say what to change, or type the new words yourself.</li>
              <li>Compare old and new, and keep it or try again.</li>
            </ol>
            <p className="mt-3 text-xs text-faint">The AI uses only your confirmed experience. Tell it something it doesn't know yet, such as a figure or a story, and Visaly sorts it into your facts when you keep the change, so every later CV and letter can use it. Your name, contact details and job titles come from your profile.</p>
          </div>
          <div className="card p-4">
            <div className="label mb-2">What Visaly learned from your changes</div>
            {doc.learned.length === 0 ? <p className="text-sm text-muted">Nothing yet. Every change you keep is used for your next CVs and letters.</p> : (
              <ul className="space-y-3">
                {doc.learned.map((l, n) => (
                  <li key={n} className="text-sm">
                    <div className="font-medium">{l.note || "Your own wording"}</div>
                    <div className="mt-0.5 text-xs text-faint">{l.part === "cv" ? "CV" : "Letter"}{l.company ? ` for ${l.company}` : ""}: “{l.after.length > 90 ? `${l.after.slice(0, 90)}…` : l.after}”</div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

function Part({ block, kind, appId, editable, picked, onPickAll, onClose, onSaved }: {
  block: Block; kind: Kind; appId: string; editable: boolean; picked: Picked | null;
  onPickAll: () => void; onClose: () => void; onSaved: (d: Doc) => void;
}) {
  const t = block.type;
  const text = picked
    ? <>{block.text.slice(0, picked.start)}<mark className="rounded bg-amber-200/70 px-0.5 text-ink">{block.text.slice(picked.start, picked.end)}</mark>{block.text.slice(picked.end)}</>
    : block.text;
  const look =
    t === "name" ? "text-[26px] font-bold tracking-tight" :
    t === "title_line" ? "text-[15px] font-medium text-muted" :
    t === "contact" ? "mb-4 text-xs text-faint" :
    t === "heading" ? "mt-6 mb-2 border-b border-line pb-1 text-[13px] font-bold uppercase tracking-wide text-teal-800" :
    t === "role" ? "mt-3 font-semibold" :
    t === "bullet" ? "relative pl-4 before:absolute before:left-0 before:content-['•']" :
    t === "skills" ? "text-[13px]" :
    t === "signoff" ? "mt-6" : "mb-3";
  return (
    <div className={`group relative ${editable ? "-mx-3 rounded-lg px-3 hover:bg-teal-50/50" : ""} ${picked ? "bg-teal-50/60" : ""}`}>
      <p data-part={editable ? block.i : undefined} className={`${look} ${editable ? "cursor-text selection:bg-amber-200" : ""}`}>{text}</p>
      {editable && !picked && (
        <button onClick={onPickAll} aria-label="Change this part" title="Change this part"
          className="absolute -right-9 top-0 hidden rounded-lg p-1.5 text-muted ring-1 ring-inset ring-line hover:bg-white hover:text-teal-700 group-hover:block focus:block">
          <PenLine className="size-3.5" /></button>
      )}
      {picked && <ChangeBox block={block} kind={kind} appId={appId} picked={picked} onClose={onClose} onSaved={onSaved} />}
    </div>
  );
}

function ChangeBox({ block, kind, appId, picked, onClose, onSaved }: {
  block: Block; kind: Kind; appId: string; picked: Picked; onClose: () => void; onSaved: (d: Doc) => void;
}) {
  const selected = block.text.slice(picked.start, picked.end);
  const [ask, setAsk] = useState("");
  const [typing, setTyping] = useState(false);
  const [own, setOwn] = useState(selected);
  const [busy, setBusy] = useState<"ai" | "save" | null>(null);
  const [addFact, setAddFact] = useState(true);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, []);
  useEffect(() => { setProposal(null); setOwn(selected); setProblem(null); }, [picked.start, picked.end, block.i]); // eslint-disable-line

  async function rewrite(instruction: string) {
    if (!instruction.trim()) return;
    setBusy("ai"); setProblem(null);
    try {
      const got = await api<Proposal>(`/applications/${appId}/editor/rewrite`, { kind, index: block.i, start: picked.start, end: picked.end, instruction });
      setProposal({ ...got, instruction }); setAddFact(true);
    } catch (e) { setProblem((e as Error).message); }
    finally { setBusy(null); }
  }
  async function keep(text: string, instruction: string, replacement: string, fact?: Fact | null) {
    setBusy("save"); setProblem(null);
    try { onSaved(await api<Doc>(`/applications/${appId}/editor/apply`, { kind, index: block.i, text, instruction, selected, replacement, fact: fact ?? null })); }
    catch (e) { setProblem((e as Error).message); setBusy(null); }
  }

  return (
    <div ref={box} className="fade-in relative z-10 my-2 rounded-xl border border-teal-200 bg-white p-4 font-sans text-[13px] normal-case tracking-normal shadow-lg" role="dialog" aria-label="Change the selected words">
      <button onClick={onClose} aria-label="Close" className="absolute right-2 top-2 rounded-lg p-1 text-faint hover:bg-canvas hover:text-ink"><X className="size-4" /></button>
      {proposal ? (
        <>
          <div className="label mb-2">Old and new</div>
          <p className="rounded-lg bg-canvas px-3 py-2 leading-relaxed">
            {diffWords(proposal.selected, proposal.replacement).map((part, n) => (
              <span key={n} className={part.added ? "rounded bg-emerald-100 text-emerald-900" : part.removed ? "rounded bg-rose-100 text-rose-800 line-through" : ""}>{part.value}</span>
            ))}
          </p>
          {proposal.fact && (
            <label className="mt-3 flex cursor-pointer items-start gap-2.5 rounded-lg bg-teal-50/70 px-3 py-2.5 ring-1 ring-inset ring-teal-200">
              <input type="checkbox" checked={addFact} onChange={(e) => setAddFact(e.target.checked)} className="mt-0.5 size-4 accent-teal-700" />
              <span>
                <span className="font-medium text-teal-900">Also add to your facts, as {FACT_KIND[proposal.fact.type] ?? "a fact"}</span>
                <span className="mt-0.5 block text-ink/80">“{proposal.fact.text}”</span>
                <span className="mt-0.5 block text-xs text-faint">Every later CV and letter can use it. You can change it on the Documents page.</span>
              </span>
            </label>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            <button onClick={() => keep(proposal.text, proposal.instruction, proposal.replacement, addFact ? proposal.fact : null)} disabled={!!busy} className="btn btn-primary">{busy === "save" ? <Spinner /> : <Check className="size-4" />}Keep the new words</button>
            <button onClick={() => rewrite(proposal.instruction)} disabled={!!busy} className="btn btn-ghost">{busy === "ai" ? <Spinner /> : <RotateCcw className="size-4" />}Try again</button>
            <button onClick={() => { setOwn(proposal.replacement); setProposal(null); setTyping(true); }} disabled={!!busy} className="btn btn-quiet"><PenLine className="size-4" />Edit it myself</button>
          </div>
        </>
      ) : typing ? (
        <>
          <label className="label mb-2 block" htmlFor={`own-${block.i}`}>Your words</label>
          <textarea id={`own-${block.i}`} value={own} onChange={(e) => setOwn(e.target.value)} rows={3} className="input w-full py-2" autoFocus />
          <div className="mt-3 flex flex-wrap gap-2">
            <button onClick={() => keep(block.text.slice(0, picked.start) + own + block.text.slice(picked.end), "", own)} disabled={!!busy || !own.trim() || own === selected} className="btn btn-primary">{busy === "save" ? <Spinner /> : <Check className="size-4" />}Save my words</button>
            <button onClick={() => setTyping(false)} className="btn btn-quiet">Ask the AI instead</button>
          </div>
        </>
      ) : (
        <>
          <label className="label mb-2 block" htmlFor={`ask-${block.i}`}>What should change?</label>
          <div className="mb-2 flex flex-wrap gap-1.5">
            {ASKS.map((a) => <button key={a} onClick={() => setAsk(a)} className={`chip ring-1 ring-inset transition ${ask === a ? "bg-teal-50 text-teal-800 ring-teal-300" : "bg-white text-muted ring-line hover:text-ink"}`}>{a}</button>)}
          </div>
          <textarea id={`ask-${block.i}`} value={ask} onChange={(e) => setAsk(e.target.value)} rows={2} autoFocus
            onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) rewrite(ask); }}
            placeholder="Anything: change this to that, lead with the 30% figure, or a new fact such as: say I cut costs by 20% in 2023" className="input w-full py-2" />
          <div className="mt-3 flex flex-wrap gap-2">
            <button onClick={() => rewrite(ask)} disabled={!!busy || !ask.trim()} className="btn btn-primary">{busy === "ai" ? <Spinner /> : <Sparkles className="size-4" />}{busy === "ai" ? "Rewriting…" : "Rewrite with AI"}</button>
            <button onClick={() => setTyping(true)} className="btn btn-quiet"><PenLine className="size-4" />Type it myself</button>
          </div>
        </>
      )}
      {problem && <p className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-rose-700">{problem}</p>}
    </div>
  );
}
