import { Check, Pencil, Star, ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";
import { api, useApi } from "../api";
import { Spinner, useToast } from "./ui";

type Block = { type: string; text: string };
type Verdict = { verdict?: "good" | "bad" | null; note?: string; rating?: number; correction?: string; at?: string };
type Sent = {
  answers: { question: string; answer: string }[]; answered_at: string | null;
  cv: Block[]; letter: Block[];
  attempt: { state: string; updated_at: string; observation: string | null } | null;
  events: { at: string; kind: string; detail: string | null; plain: string | null }[];
  email: { to: string; subject: string; body: string } | null;
  pictures: string[];
  feedback: Record<string, Verdict>;
};

const TABS = [
  { key: "how", label: "How it went" }, { key: "cv", label: "CV" }, { key: "letter", label: "Cover letter" },
  { key: "answers", label: "Form answers" },
];

export default function SentView({ appId, review }: { appId: string; review: React.ReactNode }) {
  const { data, reload } = useApi<Sent>(`/applications/${appId}/sent`);
  const [tab, setTab] = useState("how");
  if (!data) return <div className="card grid h-48 place-items-center"><Spinner /></div>;
  const tabs = [...TABS, { key: "review", label: "Letter, line by line" }];
  const count: Record<string, number> = { answers: data.answers.length };
  return (
    <div>
      <div className="mb-3 flex flex-wrap gap-1.5" role="tablist">
        {tabs.map((t) => (
          <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
            className={`rounded-full px-3.5 py-1.5 text-[13px] transition ${tab === t.key ? "bg-deep text-white" : "bg-white/60 text-muted hover:text-ink"}`}>
            {t.label}{count[t.key] ? <span className="ml-1 opacity-60">{count[t.key]}</span> : null}
          </button>
        ))}
      </div>
      {tab === "how" && <How data={data} appId={appId} reload={reload} />}
      {tab === "cv" && <Doc blocks={data.cv} part="cv" appId={appId} given={data.feedback.cv} reload={reload} empty="No CV written for this application yet." />}
      {tab === "letter" && <Doc blocks={data.letter} part="letter" appId={appId} given={data.feedback.letter} reload={reload} empty="No cover letter written for this application yet." />}
      {tab === "answers" && <Answers data={data} appId={appId} reload={reload} />}
      {tab === "review" && review}
    </div>
  );
}

function How({ data, appId, reload }: { data: Sent; appId: string; reload: () => void }) {
  const sent = data.attempt?.state === "confirmed";
  const latest = data.events[0];
  return (
    <div className="space-y-4">
      <div className="card p-5">
        <div className="label mb-1.5">Result</div>
        <p className="text-[15px] font-medium">
          {sent ? "Sent. The employer's page confirmed it." : latest?.plain ?? (latest ? latest.kind.replace("submit_", "").replace("_", " ") : "Not sent yet.")}
        </p>
        {data.attempt?.observation && <p className="mt-1 text-sm text-muted">“{data.attempt.observation.slice(0, 300)}”</p>}
        {data.email && (
          <div className="mt-4 rounded-xl bg-white/60 p-4 text-sm ring-1 ring-inset ring-black/[.04]">
            <div className="text-muted">Email to <b className="text-ink">{data.email.to}</b></div>
            <div className="mt-0.5 font-medium">{data.email.subject}</div>
            <p className="mt-2 whitespace-pre-line text-[13.5px] leading-relaxed">{data.email.body}</p>
          </div>
        )}
        {data.events.length > 0 && (
          <ol className="mt-4 space-y-1.5 border-l border-line pl-4 text-sm">
            {data.events.map((e, i) => (
              <li key={i}><span className="text-faint">{new Date(e.at).toLocaleString()}</span> · {e.plain ?? e.kind.replace("submit_", "").replace("_", " ")}</li>
            ))}
          </ol>
        )}
        {data.pictures.map((p) => (
          <a key={p} href={`/api/files/${appId}/${p}`} target="_blank" rel="noreferrer" className="mt-4 block overflow-hidden rounded-xl ring-1 ring-line">
            <img src={`/api/files/${appId}/${p}`} alt="The employer's page after sending" className="max-h-80 w-full object-cover object-top" />
          </a>
        ))}
      </div>
      <Overall appId={appId} given={data.feedback.overall} reload={reload} />
    </div>
  );
}

function Overall({ appId, given, reload }: { appId: string; given?: Verdict; reload: () => void }) {
  const [rating, setRating] = useState(given?.rating ?? 0);
  const [note, setNote] = useState(given?.note ?? "");
  const toast = useToast();
  async function save(r = rating) {
    await api(`/applications/${appId}/feedback`, { part: "overall", rating: r || null, verdict: r ? (r >= 4 ? "good" : "bad") : null, note });
    toast("Saved. Visaly writes the next ones with this in mind."); reload();
  }
  return (
    <div className="card p-5">
      <h3 className="font-semibold">How good was this application?</h3>
      <p className="mt-0.5 text-sm text-muted">Your rating and notes go into the instructions for every later CV and letter. Rated 4 or 5, it becomes an example to follow.</p>
      <div className="mt-3 flex gap-1" role="radiogroup" aria-label="Rating">
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} role="radio" aria-checked={rating === n} aria-label={`${n} of 5`} onClick={() => { setRating(n); save(n); }}>
            <Star className={`size-6 transition ${n <= rating ? "fill-amber-400 text-amber-400" : "text-slate-300 hover:text-amber-300"}`} />
          </button>
        ))}
      </div>
      <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} className="input mt-3 h-auto py-2"
        placeholder="What should Visaly do differently? E.g. “lead with the $2M figure”, “too formal”, “don't mention the Japan work for sales roles”." />
      <button onClick={() => save()} disabled={!note.trim() && !rating} className="btn btn-primary mt-2">Save feedback</button>
    </div>
  );
}

function Doc({ blocks, part, appId, given, reload, empty }: { blocks: Block[]; part: string; appId: string; given?: Verdict; reload: () => void; empty: string }) {
  if (!blocks.length) return <div className="card p-8 text-center text-sm text-muted">{empty}</div>;
  return (
    <div className="space-y-4">
      <article className="card p-7">
        {blocks.map((b, i) => {
          if (b.type === "name") return <h3 key={i} className="text-xl font-bold">{b.text}</h3>;
          if (b.type === "title_line" || b.type === "contact") return <p key={i} className="text-sm text-muted">{b.text}</p>;
          if (/heading|section/.test(b.type)) return <h4 key={i} className="label mt-5 mb-1.5">{b.text}</h4>;
          if (/bullet/.test(b.type)) return <p key={i} className="ml-4 text-[14px] leading-relaxed before:-ml-3.5 before:mr-2 before:content-['•']">{b.text}</p>;
          if (b.type === "skills") return <p key={i} className="mt-1 text-[13.5px] text-muted">{b.text}</p>;
          if (b.type === "signoff" || b.type === "signature") return <p key={i} className="mt-3 text-[14px]">{b.text}</p>;
          if (/role|job|entry/.test(b.type)) return <p key={i} className="mt-3 text-[14px] font-semibold">{b.text}</p>;
          return <p key={i} className="mt-2 text-[14px] leading-relaxed">{b.text}</p>;
        })}
      </article>
      <PartVerdict part={part} appId={appId} given={given} reload={reload} />
    </div>
  );
}

function PartVerdict({ part, appId, given, reload }: { part: string; appId: string; given?: Verdict; reload: () => void }) {
  const [verdict, setVerdict] = useState(given?.verdict ?? null);
  const [note, setNote] = useState(given?.note ?? "");
  const toast = useToast();
  async function save(v = verdict) {
    await api(`/applications/${appId}/feedback`, { part, verdict: v, note });
    toast("Saved. It goes into the instructions for the next ones."); reload();
  }
  const name = part === "cv" ? "CV" : "cover letter";
  return (
    <div className="card p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="font-semibold">Was this {name} good?</h3>
        <button onClick={() => { setVerdict("good"); save("good"); }} className={`btn ${verdict === "good" ? "btn-primary" : "btn-ghost"}`}><ThumbsUp className="size-4" />Good</button>
        <button onClick={() => setVerdict("bad")} className={`btn ${verdict === "bad" ? "bg-rose-600 text-white" : "btn-ghost"}`}><ThumbsDown className="size-4" />Not good</button>
      </div>
      {(verdict === "bad" || note) && <>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} className="input mt-3 h-auto py-2" placeholder={`What was off in this ${name}? Be specific: what to change, add or leave out.`} />
        <button onClick={() => save()} disabled={!note.trim()} className="btn btn-primary mt-2">Save</button>
      </>}
    </div>
  );
}

function Answers({ data, appId, reload }: { data: Sent; appId: string; reload: () => void }) {
  if (!data.answers.length) return <div className="card p-8 text-center text-sm text-muted">No form was filled for this application yet.</div>;
  return (
    <div className="card divide-y divide-line overflow-hidden">
      <p className="px-5 py-3 text-sm text-muted">Every answer Visaly gave on the employer's form{data.answered_at ? ` (${new Date(data.answered_at).toLocaleString()})` : ""}. Fix one and the corrected answer is used on every later form that asks it.</p>
      {data.answers.map((a) => <AnswerRow key={a.question} a={a} appId={appId} given={data.feedback[`answers:${a.question}`]} reload={reload} />)}
    </div>
  );
}

function AnswerRow({ a, appId, given, reload }: { a: { question: string; answer: string }; appId: string; given?: Verdict; reload: () => void }) {
  const [fixing, setFixing] = useState(false);
  const [text, setText] = useState(given?.correction ?? a.answer);
  const toast = useToast();
  async function send(verdict: "good" | "bad", correction?: string) {
    await api(`/applications/${appId}/feedback`, { part: "answers", question: a.question, verdict, correction, note: "" });
    setFixing(false); reload(); toast(correction ? "Corrected. Used on every later form." : "Noted");
  }
  const tick = a.answer === "yes" && a.question.length > 0;
  return (
    <div className="px-5 py-3">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-[13px] text-muted">{a.question.replace(/\*$/, "")}</div>
          <div className={`mt-0.5 whitespace-pre-line text-[14px] ${given?.correction ? "text-faint line-through" : ""}`}>{tick ? "Ticked" : a.answer}</div>
          {given?.correction && <div className="mt-0.5 text-[14px] text-emerald-800">{given.correction}</div>}
        </div>
        <div className="flex shrink-0 gap-0.5">
          <button title="Right" aria-label="Right" onClick={() => send("good")} className={`grid size-7 place-items-center rounded-lg ${given?.verdict === "good" ? "bg-deep text-white" : "text-muted hover:bg-white"}`}><Check className="size-3.5" /></button>
          <button title="Fix it" aria-label="Fix it" onClick={() => setFixing((f) => !f)} className={`grid size-7 place-items-center rounded-lg ${given?.correction ? "bg-deep text-white" : "text-muted hover:bg-white"}`}><Pencil className="size-3.5" /></button>
        </div>
      </div>
      {fixing && <div className="mt-2 flex gap-2">
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={a.answer.length > 80 ? 4 : 1} className="input h-auto py-2" />
        <button onClick={() => send("bad", text)} disabled={!text.trim()} className="btn btn-primary self-end">Save</button>
      </div>}
    </div>
  );
}
