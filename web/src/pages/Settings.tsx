import { useState } from "react";
import { KeyRound, PenLine, ShieldCheck, Mail } from "lucide-react";
import EmailConnect from "../components/EmailConnect";
import { api, useApi } from "../api";
import { PageHeader, Spinner, useToast } from "../components/ui";
import WriterPicker from "../components/WriterPicker";

type Settings = {
  submission: { mode?: string; consented_at?: string };
  discovery: { remote_only?: boolean; roles_only?: boolean; allow_unspecified?: boolean };
  sources: { id: string; label: string; key: boolean; ready: boolean }[];
  writer: "codex" | "claude" | "local";
  letter_length?: "short" | "standard" | "long";
  writers: { codex: boolean; claude: boolean };
  places?: string[];
  countries?: string[];
  country_choices?: { code: string; name: string }[];
  system?: "mac" | "windows" | "other";
  key_commands?: { app_id: string | null; app_key: string | null };
};


function Places({ saved, onSaved }: { saved: string[]; onSaved: () => void }) {
  const [text, setText] = useState(saved.join(", "));
  const changed = text.split(",").map((s) => s.trim()).filter(Boolean).join(", ") !== saved.join(", ");
  return (
    <div className="mt-3 rounded-xl bg-white/50 px-4 py-3 ring-1 ring-inset ring-black/[.05]">
      <label htmlFor="places" className="block text-sm font-medium">Preferred places</label>
      <span className="block text-xs text-muted">Cities or a region, separated by commas (for example Scotland, Dublin). Visaly looks for job boards of the sponsors there first; jobs elsewhere still come in.</span>
      <div className="mt-2 flex gap-2">
        <input id="places" className="min-w-0 flex-1 rounded-lg border border-line bg-white px-3 py-1.5 text-sm" value={text} onChange={(e) => setText(e.target.value)} placeholder="Scotland" />
        <button className="btn btn-primary h-9" disabled={!changed} onClick={async () => { await api("/settings/places", { places: text.split(",") }); onSaved(); }}>Save</button>
      </div>
    </div>
  );
}

function Countries({ saved, choices, onSaved }: { saved: string[]; choices: { code: string; name: string }[]; onSaved: () => void }) {
  const [picked, setPicked] = useState(saved);
  const changed = picked.join() !== saved.join();
  const toggle = (code: string) => setPicked((now) => (now.includes(code) ? now.filter((c) => c !== code) : [...now, code]));
  return (
    <div className="mt-3 rounded-xl bg-white/50 px-4 py-3 ring-1 ring-inset ring-black/[.05]">
      <span className="block text-sm font-medium">Countries to work in</span>
      <span className="block text-xs text-muted">Visaly searches these, looks up their visa sponsors' job boards and shows them in this order (the order you pick them in).</span>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {choices.map((c) => {
          const on = picked.includes(c.code);
          return (
            <button key={c.code} type="button" aria-pressed={on} onClick={() => toggle(c.code)}
              className={`rounded-full px-3 py-1 text-xs ring-1 ring-inset ${on ? "bg-teal-600 text-white ring-teal-600" : "bg-white text-ink ring-line hover:bg-black/[.03]"}`}>
              {on && <span className="mr-1 tabular-nums">{picked.indexOf(c.code) + 1}</span>}{c.name}
            </button>
          );
        })}
      </div>
      <div className="mt-2 flex justify-end">
        <button className="btn btn-primary h-9" disabled={!changed || picked.length === 0} onClick={async () => { await api("/settings/countries", { countries: picked }); onSaved(); }}>Save countries</button>
      </div>
    </div>
  );
}

export default function SettingsPage() {
  const { data, reload } = useApi<Settings>("/settings");
  const { data: email, setData: setEmail } = useApi<{ on: boolean; consent_at?: string }>("/email-auto");
  const toast = useToast();
  if (!data) return <div className="grid h-64 place-items-center"><Spinner /></div>;
  async function setDiscovery(key: string, value: boolean) {
    await api("/settings/discovery", { [key]: value }); reload(); toast("Saved");
  }
  const d = data.discovery;
  return (
    <div className="max-w-3xl">
      <PageHeader title="Settings" sub="How Visaly searches and applies" />
      <section className="card mb-4 p-5">
        <h2 className="mb-1 flex items-center gap-2 font-semibold"><ShieldCheck className="size-4 text-teal" />Applying</h2>
        <p className="text-sm text-muted">
          Mode: <strong className="text-ink">{data.submission.mode === "auto" ? "Automatic: Visaly sends applications that pass every check" : "Review first: you press Submit"}</strong>
          {data.submission.consented_at && <> · consent given {new Date(data.submission.consented_at).toLocaleDateString()}</>}
        </p>
        <label className="mt-4 flex cursor-pointer items-start justify-between gap-4 rounded-xl bg-white/50 px-4 py-3 ring-1 ring-inset ring-black/[.05]">
          <span>
            <span className="block text-sm font-medium">Send email applications automatically</span>
            <span className="block text-xs text-muted">When an employer takes applications by email (most Job Bank jobs), Visaly sends the email from your own mailbox with your CV and cover letter attached (connect your email below so they go from your own mailbox). Off: it opens the email for you to send.</span>
          </span>
          <input type="checkbox" className="mt-1 size-4 accent-teal-600" checked={!!email?.on}
            onChange={async (e) => { setEmail(await api("/email-auto", { on: e.target.checked })); toast(e.target.checked ? "Email applications are sent automatically" : "Email applications open for you to send"); }} />
        </label>
        <p className="mt-2 text-xs text-faint">Changing consent is deliberately not a button: ask the assistant in Claude Code to switch to review mode, so it's always your explicit choice.</p>
      </section>
      <section className="card mb-4 p-5">
        <h2 className="mb-1 flex items-center gap-2 font-semibold"><Mail className="size-4 text-teal" />Your email</h2>
        <p className="mb-4 text-sm text-muted">Connect the mailbox you apply from, so application emails arrive in your Drafts with your CV and cover letter attached.</p>
        <EmailConnect />
      </section>
      <section className="card mb-4 p-5">
        <h2 className="mb-1 flex items-center gap-2 font-semibold"><PenLine className="size-4 text-azure" />Writer</h2>
        <p className="mb-3 text-sm text-muted">Who writes the letter and CV text. Visaly does the research, checks every figure and claim, builds the PDFs and fills the forms.</p>
        <WriterPicker onPicked={reload} />
        <p className="mt-2 text-xs text-faint">If the chosen one hits its plan limit or isn't signed in, Visaly uses the other.</p>
        <LetterLength value={data?.letter_length ?? "standard"} onPicked={reload} />
      </section>
      <section className="card mb-4 p-5">
        <h2 className="mb-3 font-semibold">Search preferences</h2>
        <Row label="Only my role families" hint="Business development and project delivery titles" on={d.roles_only !== false} onChange={(v) => setDiscovery("roles_only", v)} />
        <Row label="Remote jobs only" hint="No visa signal is needed in this mode" on={!!d.remote_only} onChange={(v) => setDiscovery("remote_only", v)} />
        <Row label="Include jobs with no visa signal" hint="Ranked last" on={!!d.allow_unspecified} onChange={(v) => setDiscovery("allow_unspecified", v)} />
        <Countries saved={data.countries ?? []} choices={data.country_choices ?? []} onSaved={() => { reload(); toast("Saved: the next search covers these countries"); }} />
        <Places saved={data.places ?? []} onSaved={() => { reload(); toast("Saved: employers there are checked first"); }} />
      </section>
      <section className="card p-5">
        <h2 className="mb-3 flex items-center gap-2 font-semibold"><KeyRound className="size-4 text-azure" />Job sources</h2>
        <ul className="divide-y divide-line">
          {data.sources.map((s) => (
            <li key={s.id} className="flex items-center justify-between py-2.5 text-sm">
              <span>{s.label}</span>
              <span className={`chip ${s.ready ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>{s.ready ? "Ready" : "Needs key"}</span>
            </li>
          ))}
        </ul>
        {data.system === "windows" ? (
          <p className="mt-3 text-xs leading-relaxed text-faint">Adzuna's API key is free (developer.adzuna.com). Store it yourself in Windows Credential Manager, so Visaly never handles it. Open PowerShell and run each line; when it asks for a password, paste the key:<br />
            <code className="mt-1 block select-all break-all rounded bg-canvas px-1.5 py-0.5 text-[11px] text-ink">{data.key_commands?.app_id}</code>
            <code className="mt-1 block select-all break-all rounded bg-canvas px-1.5 py-0.5 text-[11px] text-ink">{data.key_commands?.app_key}</code></p>
        ) : (
          <p className="mt-3 text-xs leading-relaxed text-faint">Adzuna's API key is free (developer.adzuna.com). Store it yourself in the Keychain, so Visaly never handles it:<br />
            <code className="mt-1 inline-block rounded bg-canvas px-1.5 py-0.5 text-[11px] text-ink">security add-generic-password -s visaly-adzuna -a app_id -w</code> and the same with <code className="rounded bg-canvas px-1 text-[11px] text-ink">-a app_key</code>.</p>
        )}
      </section>
    </div>
  );
}

const LENGTHS = [["short", "Short", "about 285 words"], ["standard", "Standard", "about 375 words"], ["long", "Long", "about 590 words"]] as const;

/** How long cover letters are. Both writers keep to it. */
function LetterLength({ value, onPicked }: { value: string; onPicked: () => void }) {
  const toast = useToast();
  async function pick(length: string) {
    try { await api("/settings/letter-length", { length }); toast("Your next letters use this length."); onPicked(); }
    catch (e) { toast((e as Error).message, "error"); }
  }
  return (
    <div className="mt-4">
      <div className="text-sm font-medium">Cover letter length</div>
      <div role="radiogroup" aria-label="Cover letter length" className="mt-2 inline-flex flex-wrap rounded-xl bg-canvas p-1 ring-1 ring-inset ring-line">
        {LENGTHS.map(([key, name, words]) => (
          <button key={key} type="button" role="radio" aria-checked={value === key} onClick={() => pick(key)}
            className={`rounded-lg px-4 py-1.5 text-left text-sm transition ${value === key ? "bg-white font-semibold text-teal-800 shadow-sm ring-1 ring-inset ring-teal-500/40" : "text-muted hover:text-ink"}`}>
            {name} <span className="text-xs font-normal text-faint">{words}</span></button>
        ))}
      </div>
    </div>
  );
}

function Row({ label, hint, on, onChange }: { label: string; hint: string; on: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center justify-between gap-4 py-2.5">
      <div><div className="text-sm font-medium">{label}</div><div className="text-xs text-muted">{hint}</div></div>
      <button role="switch" aria-checked={on} onClick={() => onChange(!on)} className={`relative h-6 w-10 shrink-0 rounded-full transition ${on ? "brand-gradient" : "bg-slate-200"}`}>
        <span className={`absolute top-0.5 size-5 rounded-full bg-white shadow transition-all ${on ? "left-[18px]" : "left-0.5"}`} />
      </button>
    </label>
  );
}
