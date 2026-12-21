import { ArrowUp, Sparkles, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { Spinner } from "./ui";

type Msg = { role: "user" | "assistant"; content: string };
const STARTERS = [
  "Find project manager jobs",
  "What needs me today?",
  "How are my applications?",
  "Find business development roles in Sweden",
];

export default function Assistant({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const navigate = useNavigate();

  useEffect(() => { if (open) { api<Msg[]>("/chat").then(setMessages).catch(() => {}); setTimeout(() => input.current?.focus(), 80); } }, [open]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, busy]);

  async function send(message: string) {
    if (!message.trim() || busy) return;
    setMessages((m) => [...m, { role: "user", content: message }]);
    setText(""); setBusy(true);
    try {
      const r = await api<{ text: string; action?: { go?: string } }>("/chat", { message });
      setMessages((m) => [...m, { role: "assistant", content: r.text }]);
      if (r.action?.go) setTimeout(() => navigate(r.action!.go!), 700);
    } catch (e) {
      setMessages((m) => [...m, { role: "assistant", content: (e as Error).message }]);
    } finally { setBusy(false); }
  }

  return (
    <>
      <div onClick={onClose} className={`fixed inset-0 z-40 bg-deep/20 backdrop-blur-[2px] transition-opacity ${open ? "opacity-100" : "pointer-events-none opacity-0"}`} />
      <section aria-hidden={!open} className={`fixed inset-y-0 right-0 z-50 flex w-full max-w-[420px] flex-col bg-white shadow-2xl transition-transform duration-300 ease-[cubic-bezier(.2,.8,.2,1)] ${open ? "translate-x-0" : "translate-x-full"}`}>
        <header className="relative overflow-hidden border-b border-line px-5 py-4">
          <div className="aurora opacity-60" />
          <div className="relative flex items-center gap-3">
            <div className="grid size-9 place-items-center rounded-xl brand-gradient text-white shadow-md shadow-teal-500/25"><Sparkles className="size-4" /></div>
            <div className="flex-1">
              <div className="font-semibold">Visaly assistant</div>
              <div className="text-xs text-muted">Runs on your computer. Nothing leaves it.</div>
            </div>
            <button onClick={onClose} className="btn btn-quiet size-9 px-0" aria-label="Close"><X className="size-4" /></button>
          </div>
        </header>

        <div className="scroll-thin flex-1 space-y-3 overflow-y-auto px-5 py-5">
          {messages.length === 0 && (
            <div className="pt-6">
              <p className="text-sm text-muted">Ask in plain words. I can search for jobs, tell you what needs you and how your applications are going.</p>
              <div className="mt-4 flex flex-wrap gap-2">
                {STARTERS.map((s) => <button key={s} onClick={() => send(s)} className="rounded-full border border-line px-3 py-1.5 text-xs font-medium text-ink transition hover:border-teal hover:bg-teal-50">{s}</button>)}
              </div>
            </div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={`fade-in flex ${m.role === "user" ? "justify-end" : ""}`}>
              <div className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed ${
                m.role === "user" ? "rounded-br-md bg-deep text-white" : "rounded-bl-md bg-canvas text-ink"}`}>{m.content}</div>
            </div>
          ))}
          {busy && <div className="flex items-center gap-2 text-xs text-muted"><Spinner className="size-3.5" />Thinking…</div>}
          <div ref={end} />
        </div>

        <form onSubmit={(e) => { e.preventDefault(); send(text); }} className="border-t border-line p-3">
          <div className="flex items-end gap-2 rounded-2xl border border-line bg-canvas p-1.5 focus-within:border-teal focus-within:ring-4 focus-within:ring-teal/15">
            <textarea ref={input} rows={1} value={text} onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }}
              placeholder="Ask Visaly…" className="max-h-32 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none placeholder:text-faint" />
            <button disabled={!text.trim() || busy} className="btn btn-primary size-9 rounded-xl px-0" aria-label="Send"><ArrowUp className="size-4" /></button>
          </div>
        </form>
      </section>
    </>
  );
}
