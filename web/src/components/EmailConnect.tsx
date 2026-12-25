import { CheckCircle2, Copy, ExternalLink, Loader2, MailCheck, MailWarning } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api, useApi } from "../api";
import { useToast } from "./ui";

type Provider = { name: string; two_step: string; app_passwords: string; what: string };
export type EmailConnection = {
  address: string | null; provider: string | null; provider_info: Provider | null; stored: boolean;
  command: string | null; store: string; system: "mac" | "windows" | "other";
};

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="mt-0.5 grid size-6 shrink-0 place-items-center rounded-full bg-teal-600 text-xs font-semibold text-white">{n}</span>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold text-ink">{title}</div>
        <div className="mt-1 space-y-1.5 text-sm text-ink/75">{children}</div>
      </div>
    </li>
  );
}

function LinkButton({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} target="_blank" rel="noopener noreferrer" className="btn btn-ghost mt-1 h-8 px-3 text-xs"><ExternalLink className="size-3.5" />{children}</a>;
}

/** Connect the candidate's mailbox with an app password: what it gives, every step for their
 * provider and computer, and a check. Shown in Settings, on Replies and in set-up. */
export default function EmailConnect({ compact = false }: { compact?: boolean }) {
  const { data: c, reload } = useApi<EmailConnection>("/email/connection");
  const toast = useToast();
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; error?: string; drafts?: string } | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {  // "Connect your email" from the email pop-up lands here
    if (c && window.location.hash === "#email") document.getElementById("email")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [c]);
  if (!c) return <div className="py-4"><Loader2 className="size-4 animate-spin text-teal" /></div>;
  const p = c.provider_info;
  const win = c.system === "windows";
  const test = async () => {
    setTesting(true); setResult(null);
    try { setResult(await api("/email/connection/test", {})); reload(); }
    catch (e) { setResult({ ok: false, error: (e as Error).message }); } finally { setTesting(false); }
  };
  const copy = () => { navigator.clipboard?.writeText(c.command ?? ""); toast("Copied. Now paste it in " + (win ? "PowerShell." : "Terminal.")); };
  const showSteps = !c.stored || open || (result && !result.ok);

  return (
    <div id="email" className="space-y-4">
      <div className={`flex items-start gap-3 rounded-xl px-4 py-3 ring-1 ring-inset ${c.stored ? "bg-emerald-50 ring-emerald-200/70" : "bg-amber-50 ring-amber-200/70"}`}>
        {c.stored ? <MailCheck className="mt-0.5 size-4 shrink-0 text-emerald-700" /> : <MailWarning className="mt-0.5 size-4 shrink-0 text-amber-700" />}
        <div className="flex-1 text-sm">
          <div className="font-semibold">{c.stored ? `Connected: ${c.address}` : `Not connected yet${c.address ? `: ${c.address}` : ""}`}</div>
          <div className="mt-0.5 text-ink/70">{c.stored
            ? "Application emails go into your Drafts with your CV and cover letter attached, automatic ones are sent from your mailbox, and employers' replies are read."
            : "Until you connect it, an application email opens written but without your CV and cover letter, and you drag them in yourself."}</div>
        </div>
        {c.stored && <button onClick={() => setOpen(!open)} className="btn btn-ghost h-8 px-3 text-xs">{open ? "Hide the steps" : "Show the steps"}</button>}
      </div>

      {showSteps && !c.address && <p className="text-sm text-ink/75">First add the email address you apply with on your Profile page. Then come back here.</p>}
      {showSteps && c.address && !p && <p className="text-sm text-ink/75">Visaly can connect Gmail, Outlook, Hotmail, iCloud and Yahoo addresses. {c.address} is not one of those, so emails open in your mail program and you attach the CV and letter yourself.</p>}

      {showSteps && c.address && p && <>
        {!compact && <p className="text-sm text-ink/75">
          It takes about 3 minutes, once. You make a special password for Visaly at {p.name} (an <strong>app password</strong>), then save it on this computer. Your normal {p.name} password is never used, and Visaly never sees the app password: it stays in {c.store}. You can delete it at {p.name} any time and Visaly stops at once.
        </p>}
        <ol className="space-y-4">
          <Step n={1} title={`Turn on 2-Step Verification at ${p.name}`}>
            <p>App passwords only exist when 2-Step Verification is on. If it is on already, go to step 2.</p>
            <LinkButton href={p.two_step}>Open 2-Step Verification</LinkButton>
          </Step>
          <Step n={2} title="Create an app password named Visaly">
            <p>Open the page below, signed in as <strong>{c.address}</strong>. Type <strong>Visaly</strong> as the name and press <strong>Create</strong>.</p>
            <p>{p.what} Copy it, and keep the page open until step 3 is done: it is shown only once.</p>
            <LinkButton href={p.app_passwords}>Open App passwords</LinkButton>
          </Step>
          <Step n={3} title={`Save it on this computer (${win ? "PowerShell" : "Terminal"})`}>
            {win
              ? <p>Press the Windows key, type <strong>PowerShell</strong> and press Enter. Copy the line below, right-click in the PowerShell window to paste it, and press Enter.</p>
              : <p>Press <strong>⌘ Space</strong>, type <strong>Terminal</strong> and press Return. Copy the line below, paste it in Terminal (⌘V) and press Return.</p>}
            {c.command && <div className="mt-1 flex items-stretch gap-2">
              <code className="block flex-1 select-all break-all rounded-lg bg-black/[.05] px-3 py-2 text-xs">{c.command}</code>
              <button onClick={copy} className="btn btn-ghost h-auto px-3 text-xs"><Copy className="size-3.5" />Copy</button>
            </div>}
            {win
              ? <p>When it asks for a password, <strong>right-click</strong> to paste the app password (Ctrl+V can type the wrong characters there) and press Enter. Nothing shows while you paste; that is normal. It says <em>CMDKEY: Credential added successfully</em>.</p>
              : <p>It asks <em>password data for new item</em>: paste the app password (⌘V) and press Return. Then it asks <em>retype password data</em>: paste it again and press Return. Nothing shows while you paste; that is normal. Spaces in the code do not matter.</p>}
          </Step>
          <Step n={4} title="Test it">
            <p>Visaly signs in to your mailbox once and changes nothing.</p>
            <button onClick={test} disabled={testing} className="btn btn-primary mt-1 h-9 px-4 text-sm">
              {testing ? <Loader2 className="size-4 animate-spin" /> : <CheckCircle2 className="size-4" />}Test the connection
            </button>
          </Step>
        </ol>
      </>}
      {c.stored && !showSteps && <button onClick={test} disabled={testing} className="btn btn-ghost h-9 px-4 text-sm">
        {testing ? <Loader2 className="size-4 animate-spin" /> : <CheckCircle2 className="size-4" />}Test the connection
      </button>}
      {result && (result.ok
        ? <p className="rounded-xl bg-emerald-50 px-4 py-3 text-sm text-emerald-900 ring-1 ring-inset ring-emerald-200/70">It works. Visaly signed in to {c.address} and found your Drafts folder. Every application email will now arrive there with your CV and cover letter attached.</p>
        : <p className="rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-900 ring-1 ring-inset ring-rose-200/70">{result.error}</p>)}
    </div>
  );
}
