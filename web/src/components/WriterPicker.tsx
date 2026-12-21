import { Check, Copy, Download, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, useApi, type Task } from "../api";
import { Spinner, useToast } from "./ui";

type Cli = { found: boolean; signed_in: boolean | null; bundled: boolean; where: string | null };
type Local = { state: "ready" | "can_install" | "needs_model" | "needs_app"; engine: "mlx" | "ollama"; download?: string };
type View = { writers: { codex: Cli; claude: Cli; local: Local }; chosen: string | null; system: "mac" | "windows" | "other" };
type Id = "codex" | "claude" | "local";

const NAMES: Record<Id, { label: string; hint: string }> = {
  codex: { label: "Codex", hint: "Uses your ChatGPT plan" },
  claude: { label: "Claude", hint: "Uses your Claude plan" },
  local: { label: "On this computer", hint: "Free backup, slower and plainer writing" },
};

function Line({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <span className="mt-1 flex items-center gap-2">
      <code className="min-w-0 flex-1 truncate rounded-lg bg-white px-2 py-1.5 text-[12.5px] ring-1 ring-inset ring-line">{text}</code>
      <button type="button" className="btn btn-ghost h-8 px-2" aria-label="Copy" onClick={() => { navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); }}>
        {done ? <Check className="size-4 text-emerald-600" /> : <Copy className="size-4" />}</button>
    </span>
  );
}

/** What a writer still needs, as numbered steps the candidate can copy one by one. */
function Guide({ id, cli, system }: { id: "codex" | "claude"; cli: Cli; system: View["system"] }) {
  const win = system === "windows";
  const shell = win ? "PowerShell (Start menu, type PowerShell)" : "Terminal (Applications, Utilities)";
  if (cli.found && cli.signed_in === false) return (
    <ol className="list-decimal space-y-2 pl-5">
      <li>Open {shell}.</li>
      {id === "claude"
        ? <li>Run Claude and sign in with your Claude account: type <code>/login</code> when it opens, then close it.<Line text={cli.bundled && cli.where ? `& "${cli.where}"` : "claude"} /></li>
        : <li>Sign in with your ChatGPT account (a browser page opens):<Line text="codex login" /></li>}
      <li>Come back here and press Look again.</li>
    </ol>
  );
  return (
    <ol className="list-decimal space-y-2 pl-5">
      <li>Open {shell}.</li>
      {id === "claude" ? (<>
        <li>Install Claude Code (the official installer from claude.ai, one line):<Line text={win ? "irm https://claude.ai/install.ps1 | iex" : "curl -fsSL https://claude.ai/install.sh | bash"} /></li>
        <li>Close {win ? "PowerShell" : "Terminal"}, open it again, run Claude and type <code>/login</code> to sign in:<Line text="claude" /></li>
      </>) : (<>
        {win
          ? <li>Install Node.js, which Codex needs (skip if you have it):<Line text="winget install -e --id OpenJS.NodeJS.LTS" /></li>
          : <li>If you use the ChatGPT app for Mac, Codex comes with it: just press Look again. Otherwise install it with Homebrew:<Line text="brew install codex" /></li>}
        {win && <li>Close PowerShell, open it again and install Codex:<Line text="npm install -g @openai/codex" /></li>}
        <li>Sign in with your ChatGPT account (a browser page opens):<Line text="codex login" /></li>
      </>)}
      <li>Come back here and press Look again.</li>
    </ol>
  );
}

/** Pick who writes: Codex or Claude on the candidate's own plan, or the free local backup.
 *  Shows what each still needs and checks again after an install or sign-in. */
export default function WriterPicker({ onPicked }: { onPicked?: () => void }) {
  const toast = useToast();
  const { data, reload, loading } = useApi<View>("/writers");
  const { data: tasks } = useApi<Task[]>("/tasks", 4000);
  const job = tasks?.find((t) => t.kind === "local_setup");
  const settingUp = job?.status === "queued" || job?.status === "running";
  const was = useRef(false);
  useEffect(() => { if (was.current && !settingUp) reload(); was.current = settingUp; }, [settingUp]); // eslint-disable-line
  const [open, setOpen] = useState<Id | null>(null);
  if (!data) return <Spinner />;
  const w = data.writers;
  const ready = (id: Id) => id === "local" ? w.local.state === "ready" : w[id].found && w[id].signed_in !== false;
  const state = (id: Id) => id === "local"
    ? (settingUp ? "Setting up…" : w.local.state === "ready" ? "Ready" : "Needs a one-time set-up")
    : !w[id].found ? "Not installed" : w[id].signed_in === false ? "Sign in needed" : "Ready";
  const pick = async (id: Id) => {
    if (!ready(id)) { setOpen(id); return; }
    try { await api("/settings/writer", { writer: id }); reload(); onPicked?.(); } catch (e) { toast((e as Error).message, "error"); }
  };
  const setUp = async () => { try { await api("/writers/local/setup", {}); toast("Setting up the writer on this computer: a 2-3 GB download, once"); } catch (e) { toast((e as Error).message, "error"); } };
  const shown = open ?? (["codex", "claude"] as Id[]).find((id) => !ready(id) && !ready(id === "codex" ? "claude" : "codex")) ?? null;

  return (
    <div>
      <div role="radiogroup" className="grid gap-2 sm:grid-cols-3">
        {(["codex", "claude", "local"] as Id[]).map((id) => {
          const on = data.chosen === id; const ok = ready(id);
          return (
            <button key={id} type="button" role="radio" aria-checked={on} onClick={() => pick(id)}
              className={`rounded-xl p-3.5 text-left ring-1 ring-inset transition ${on ? "bg-teal-50 ring-2 ring-teal-600" : "bg-white ring-line hover:ring-teal-400"}`}>
              <div className="flex items-center gap-1.5 font-medium">{on && <Check className="size-4 text-teal-700" />}{NAMES[id].label}</div>
              <div className="text-xs text-muted">{NAMES[id].hint}</div>
              <div className={`chip mt-2 ${ok ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"}`}>{state(id)}</div>
            </button>);
        })}
      </div>
      {shown && shown !== "local" && (
        <div className="mt-3 rounded-xl bg-canvas p-4 text-sm ring-1 ring-inset ring-line">
          <p className="mb-2 font-medium">{NAMES[shown].label}: {state(shown) === "Sign in needed" ? "sign in once" : "install it in a few minutes"}</p>
          <Guide id={shown} cli={w[shown]} system={data.system} />
        </div>
      )}
      {shown === "local" && w.local.state !== "ready" && (
        <div className="mt-3 rounded-xl bg-canvas p-4 text-sm ring-1 ring-inset ring-line">
          <p className="font-medium">The writer on this computer</p>
          <p className="mt-1 text-muted">A small free model (Qwen) that runs on your computer, used when Codex and Claude are not available. It needs about 3 GB of space and writes plainer letters.</p>
          {w.local.state === "needs_app" ? (
            <ol className="mt-2 list-decimal space-y-2 pl-5">
              <li>Download and install Ollama, the free app that runs the model: <a className="font-medium text-teal-700 underline" href={w.local.download} target="_blank" rel="noreferrer">ollama.com/download</a>. Open it once.</li>
              <li>Come back and press <b>Set up</b>: Visaly downloads the model.</li>
            </ol>) : null}
          <button type="button" className="btn btn-primary mt-3 h-9" disabled={settingUp || w.local.state === "needs_app"} onClick={setUp}>
            {settingUp ? <><Spinner className="size-4 text-white" />{job?.progress || "Setting up…"}</> : <><Download className="size-4" />Set up</>}</button>
          {job?.status === "failed" && !settingUp && <p className="mt-2 text-xs text-rose-700">{job.error}</p>}
        </div>
      )}
      <button type="button" className="btn btn-ghost mt-3 h-9" disabled={loading} onClick={reload}><RefreshCw className="size-4" />Look again</button>
    </div>
  );
}
