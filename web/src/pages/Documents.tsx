import { AlertTriangle, BookOpen, Check, ChevronRight, Download, ExternalLink, FileText, Folder, FolderOpen, FolderUp, HelpCircle, Pencil, Plus, RefreshCw, Search, Trash2, Upload } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";
import { api, useApi, type Task } from "../api";
import { PageHeader, Spinner, useToast } from "../components/ui";
import { fromDrop, fromInput, send, summary, type Picked } from "../files";

type Doc = {
  name: string; kind: string; label: string; characters: number; added: string; readable: boolean;
  has_file: boolean; new: boolean; cited: boolean; preview: string;
};
type Fact = { id: string; key?: string; text: string; source?: string; skills: string[]; new?: boolean; edited?: boolean; own?: boolean };
type Knowledge = {
  built: boolean; built_at?: string; confirmed?: boolean; confirmed_at?: string; unconfirmed?: number;
  new_by_tab?: Record<string, number>;
  current_title?: string; facts?: Record<string, Fact[]>;
  stories?: { key?: string; id: string; situation: string; action: string; result: string; skills: string[]; confirmed: boolean; new?: boolean }[];
  values?: { key?: string; text: string; families: string[]; confirmed: boolean; new?: boolean }[];
  motivation?: { key?: string; text: string; when: string[]; confirmed: boolean; new?: boolean }[];
  inferences?: { key?: string; claim: string; shown_as: string; confidence: string; confirmed: boolean; new?: boolean }[];
  gaps?: { question: string; answer?: string | null }[];
};
type Entry = { name: string; files?: number; size?: number; changed: number; type?: string };
type Listing = { path: string; parts: string[]; folders: Entry[]; files: Entry[] };

const FACT_LABEL: Record<string, string> = {
  achievement: "Achievements", role: "Roles", duty: "What you did in each role", project: "Projects",
  initiative: "Initiatives", certification: "Certificates", education: "Education", tool: "Tools",
  language: "Languages", award: "Awards", promotion: "Promotions", volunteer: "Volunteering",
};
const FACT_ORDER = ["achievement", "role", "project", "certification", "education", "initiative", "duty", "tool", "language", "award", "promotion", "volunteer"];
const FOLDER_NAME: Record<string, string> = { CV: "CVs", "Cover letter": "Cover letters", Certificate: "Certificates", Degree: "Degrees and transcripts" };
const DOC_ORDER = ["CV", "Cover letter", "Certificate", "Degree", "LinkedIn profile", "Your answers", "Other"];
const STAGE_ORDER = ["Ready to send", "Being prepared", "Sent - waiting for a reply", "Interviews and tests", "Offers", "Not selected"];

const fileUrl = (path: string, download = false) => `/api/library/file?path=${encodeURIComponent(path)}${download ? "&download=true" : ""}`;
const docUrl = (name: string) => `/api/documents/file?name=${encodeURIComponent(name)}`;
const bytes = (n = 0) => n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`;
const day = (t: number) => new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });

/** One row of the left-hand list: a folder with its count, and a dot when something in it is new. */
function NavRow({ on, icon, name, count, dot, warn, onClick }: { on: boolean; icon?: ReactNode; name: string; count?: number; dot?: boolean; warn?: boolean; onClick: () => void }) {
  return (
    <li>
      <button onClick={onClick} aria-current={on || undefined}
        className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[13.5px] transition ${on ? "bg-teal-600 text-white" : warn ? "text-amber-900 hover:bg-amber-50" : "text-ink/80 hover:bg-canvas"}`}>
        {icon ?? <Folder className={`size-4 shrink-0 ${on ? "text-white" : "fill-teal/15 text-teal"}`} />}
        <span className="min-w-0 flex-1 truncate">{name}</span>
        {dot && <span className={`size-1.5 shrink-0 rounded-full ${on ? "bg-white" : "bg-amber-500"}`} title="Something new" />}
        {count !== undefined && <span className={`shrink-0 text-xs tabular-nums ${on ? "text-white/80" : warn ? "font-semibold text-amber-700" : "text-faint"}`}>{count}</span>}
      </button>
    </li>
  );
}
const NavLabel = ({ children }: { children: ReactNode }) => <li className="px-2.5 pb-1 pt-3 text-[11.5px] font-medium text-faint first:pt-0">{children}</li>;

/** Two panes: folders on the left, what is in the chosen one on the right. */
function Explorer({ nav, children }: { nav: ReactNode; children: ReactNode }) {
  return (
    <div className="card grid min-h-[520px] overflow-hidden p-0 md:grid-cols-[230px_minmax(0,1fr)]">
      <nav className="border-b border-line/70 bg-white/35 p-2.5 md:border-b-0 md:border-r"><ul>{nav}</ul></nav>
      <div className="min-w-0 p-4 md:p-5">{children}</div>
    </div>
  );
}

export default function Documents() {
  const { data: docs, reload } = useApi<{ documents: Doc[]; pending: number; supported: string[] }>("/documents");
  const { data: kb, reload: reloadKb } = useApi<Knowledge>("/knowledge");
  const { data: tasks } = useApi<Task[]>("/tasks", 5000);
  const [busy, setBusy] = useState("");
  const [tab, setTab] = useState<"files" | "knows">(new URLSearchParams(window.location.search).get("tab") === "knows" ? "knows" : "files");
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const building = tasks?.find((t) => t.kind === "kb" && (t.status === "queued" || t.status === "running"));
  const lastBuild = tasks?.find((t) => t.kind === "kb");
  const questions = (kb?.gaps ?? []).filter((g) => !g.answer).length;

  async function upload(picked: Picked[]) {
    const sent = await send(picked, setBusy);
    toast(summary(sent), sent.failed.length || sent.warnings.length ? "error" : undefined);
    sent.failed.concat(sent.warnings).slice(0, 3).forEach((line) => toast(line, "error"));
    reload();
  }
  async function reveal() {
    try { await api("/documents/reveal", {}); } catch (e) { toast((e as Error).message, "error"); }
  }
  async function rebuild() {
    await api("/knowledge/rebuild", {});
    toast("Updating what Visaly knows: one strong-model call, a few minutes.");
  }

  return (
    <div className="relative max-w-6xl"
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDrag(false); }}
      onDrop={async (e) => { e.preventDefault(); setDrag(false); upload(await fromDrop(e.dataTransfer)); }}>
      {drag && (
        <div className="pointer-events-none fixed inset-0 z-40 grid place-items-center bg-teal-900/10 backdrop-blur-[2px]">
          <div className="rounded-2xl border-2 border-dashed border-teal bg-white px-10 py-8 text-center shadow-lg">
            <Upload className="mx-auto size-7 text-teal" />
            <p className="mt-2 font-semibold">Drop files or folders to add them</p>
            <p className="text-sm text-muted">PDF, Word, text or Markdown</p>
          </div>
        </div>
      )}
      <input ref={input} type="file" multiple hidden accept=".pdf,.docx,.txt,.md" onChange={(e) => { upload(fromInput(e.target.files)); e.target.value = ""; }} />
      <input ref={folderInput} type="file" hidden {...{ webkitdirectory: "", directory: "" }} onChange={(e) => { upload(fromInput(e.target.files)); e.target.value = ""; }} />
      <PageHeader title="Documents" sub="Your files and everything Visaly has learnt from them. Drop files or folders anywhere on this page."
        actions={busy ? <span className="flex items-center gap-2 text-sm text-muted"><Spinner />{busy}</span> : (
          <div className="flex flex-wrap gap-2">
            <button className="btn btn-primary h-9" onClick={() => input.current?.click()}><Upload className="size-4" />Upload files</button>
            <button className="btn btn-primary h-9" onClick={() => folderInput.current?.click()}><FolderUp className="size-4" />Upload folder</button>
            <button className="btn btn-ghost h-9" onClick={reveal} title="Open the same folders on your computer"><FolderOpen className="size-4" />On my computer</button>
          </div>
        )} />

      {((docs?.pending ?? 0) > 0 || building) && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-2xl bg-teal-50/70 px-4 py-3 text-sm ring-1 ring-inset ring-teal/20">
          {building ? <span className="flex items-center gap-2"><Spinner />Updating what Visaly knows… {building.progress}</span> : <>
            <span className="min-w-[220px] flex-1"><b className="font-semibold">{docs?.pending} new {docs?.pending === 1 ? "file isn't" : "files aren't"} in what Visaly knows yet.</b> Updating reads them and sorts them into facts and stories.</span>
            <button onClick={rebuild} className="btn btn-primary h-9"><RefreshCw className="size-4" />Update what Visaly knows</button>
          </>}
        </div>
      )}
      {lastBuild?.status === "failed" && !building && <div className="mb-4 rounded-2xl bg-rose-50 px-4 py-3 text-sm text-rose-700 ring-1 ring-inset ring-rose-200">The last update failed: {lastBuild.error?.slice(0, 200)}</div>}

      <div className="mb-3 inline-flex rounded-xl bg-white/60 p-1 ring-1 ring-inset ring-black/[.05]" role="tablist">
        {([["files", "Files", docs?.documents.length], ["knows", "What Visaly knows", undefined]] as const).map(([key, label, n]) => (
          <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
            className={`flex items-center gap-2 rounded-lg px-3.5 py-1.5 text-sm transition ${tab === key ? "bg-white font-medium shadow-sm" : "text-muted hover:text-ink"}`}>
            {label}{n !== undefined && <span className="text-xs text-faint">{n}</span>}
            {key === "knows" && questions > 0 && <span className="rounded-full bg-amber-400 px-1.5 text-[11px] font-semibold text-amber-950">{questions} to answer</span>}
            {key === "knows" && (kb?.unconfirmed ?? 0) > 0 && <span className="rounded-full bg-teal-600 px-1.5 text-[11px] font-semibold text-white">{kb?.unconfirmed} new</span>}
          </button>
        ))}
      </div>

      {tab === "files" ? <Files docs={docs?.documents} reload={reload} /> : <KnowledgeView kb={kb} reload={reloadKb} />}
    </div>
  );
}

type Place = { area: "mine"; label: string } | { area: "apps"; path: string };

/** The candidate's files: their own documents by kind, and every application's files by where
 * it stands. */
function Files({ docs, reload }: { docs?: Doc[]; reload: () => void }) {
  const [place, setPlace] = useState<Place>({ area: "mine", label: "CV" });
  const [find, setFind] = useState("");
  const { data: stages } = useApi<Listing>("/library?path=Applications", 30000);
  const appPath = place.area === "apps" ? place.path : null;
  const { data: listing } = useApi<Listing>(appPath ? `/library?path=${encodeURIComponent(appPath)}` : null);
  const groups = (docs ?? []).reduce<Record<string, Doc[]>>((acc, d) => { (acc[d.label] ??= []).push(d); return acc; }, {});
  const labels = [...DOC_ORDER.filter((l) => groups[l]), ...Object.keys(groups).filter((l) => !DOC_ORDER.includes(l))];
  const stageList = [...(stages?.folders ?? [])].sort((a, b) => STAGE_ORDER.indexOf(a.name) - STAGE_ORDER.indexOf(b.name));
  const q = find.trim().toLowerCase();
  const toast = useToast();
  async function remove(name: string) {
    if (!confirm(`Stop using “${name}”? It's moved aside, not deleted.`)) return;
    try { await api("/documents/remove", { name }); reload(); } catch (e) { toast((e as Error).message, "error"); }
  }
  const nav = <>
    <NavLabel>Your documents</NavLabel>
    {!docs ? <li className="p-2"><Spinner /></li> : labels.map((l) => (
      <NavRow key={l} on={place.area === "mine" && place.label === l} name={FOLDER_NAME[l] ?? l} count={groups[l].length}
        dot={groups[l].some((d) => d.new)} onClick={() => { setPlace({ area: "mine", label: l }); setFind(""); }} />
    ))}
    <NavLabel>Applications</NavLabel>
    {stageList.map((s) => (
      <NavRow key={s.name} on={!!appPath && appPath.split("/")[1] === s.name} name={s.name.replace("Sent - waiting for a reply", "Sent, awaiting reply")} count={s.files}
        onClick={() => { setPlace({ area: "apps", path: `Applications/${s.name}` }); setFind(""); }} />
    ))}
    {stages && !stageList.length && <li className="px-2.5 text-xs text-faint">None yet</li>}
  </>;

  const head = (title: ReactNode, extra?: ReactNode) => (
    <div className="mb-3 flex flex-wrap items-center gap-3">
      <h2 className="min-w-0 flex-1 truncate font-semibold">{title}</h2>
      {extra}
      <label className="relative">
        <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-faint" />
        <input value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find in this folder" className="input h-8 w-48 pl-8 text-sm" />
      </label>
    </div>
  );

  if (place.area === "mine") {
    const rows = (groups[place.label] ?? []).filter((d) => !q || d.name.toLowerCase().includes(q));
    return (
      <Explorer nav={nav}>
        {head(FOLDER_NAME[place.label] ?? place.label)}
        <ul className="divide-y divide-line/60">
          {rows.map((d) => (
            <li key={d.name} className="group flex items-center gap-3 py-2" title={d.preview}>
              <FileText className={`size-4 shrink-0 ${d.readable ? "text-teal" : "text-amber-500"}`} />
              <a href={docUrl(d.name)} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate text-sm hover:text-teal-700 hover:underline">{d.name}</a>
              <span className="hidden shrink-0 text-xs sm:inline">
                {!d.readable ? <span className="text-amber-700">Almost no readable text</span>
                  : d.new ? <span className="font-medium text-teal-700">New</span>
                  : <span className="text-faint">{d.characters.toLocaleString()} characters</span>}
              </span>
              <a href={docUrl(d.name)} target="_blank" rel="noreferrer" aria-label={`Open ${d.name}`} className="text-faint hover:text-teal-700"><ExternalLink className="size-4" /></a>
              {d.kind !== "notes" ? <button onClick={() => remove(d.name)} aria-label={`Stop using ${d.name}`} className="text-faint opacity-0 transition hover:text-rose-600 group-hover:opacity-100 focus:opacity-100"><Trash2 className="size-4" /></button> : <span className="w-4" />}
            </li>
          ))}
          {!rows.length && <li className="py-6 text-sm text-muted">{q ? "Nothing matches." : "No files here yet. Upload them with the buttons above."}</li>}
        </ul>
      </Explorer>
    );
  }

  const parts = listing?.parts ?? place.path.split("/");
  const folders = (listing?.folders ?? []).filter((f) => !q || f.name.toLowerCase().includes(q));
  const files = (listing?.files ?? []).filter((f) => !q || f.name.toLowerCase().includes(q));
  const crumbs = (
    <span className="flex flex-wrap items-center gap-1">
      {parts.slice(1).map((p, i, all) => (
        <span key={i} className="flex items-center gap-1">
          {i > 0 && <ChevronRight className="size-3.5 text-faint" />}
          {i < all.length - 1 ? <button onClick={() => setPlace({ area: "apps", path: parts.slice(0, i + 2).join("/") })} className="font-normal text-muted hover:text-ink">{p}</button> : p}
        </span>
      ))}
    </span>
  );
  return (
    <Explorer nav={nav}>
      {head(crumbs)}
      {!listing ? <Spinner /> : (
        <ul className="divide-y divide-line/60">
          {folders.map((f) => (
            <li key={f.name}>
              <button onClick={() => { setPlace({ area: "apps", path: `${place.path}/${f.name}` }); setFind(""); }} className="flex w-full items-center gap-3 py-2 text-left hover:text-teal-700">
                <Folder className="size-4 shrink-0 fill-teal/15 text-teal" />
                <span className="min-w-0 flex-1 truncate text-sm">{f.name}</span>
                <span className="shrink-0 text-xs text-faint">{day(f.changed)} · {f.files} {f.files === 1 ? "file" : "files"}</span>
                <ChevronRight className="size-4 shrink-0 text-faint" />
              </button>
            </li>
          ))}
          {files.map((f) => {
            const at = `${place.path}/${f.name}`;
            const opens = ["pdf", "txt", "md"].includes(f.type ?? "");
            return (
              <li key={f.name} className="flex items-center gap-3 py-2">
                <FileText className="size-4 shrink-0 text-slate-500" />
                {opens ? <a href={fileUrl(at)} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate text-sm hover:text-teal-700 hover:underline">{f.name}</a>
                  : <span className="min-w-0 flex-1 truncate text-sm">{f.name}</span>}
                <span className="hidden shrink-0 text-xs text-faint sm:inline">{bytes(f.size)}</span>
                <a href={fileUrl(at, true)} aria-label={`Download ${f.name}`} className="text-faint hover:text-teal-700"><Download className="size-4" /></a>
              </li>
            );
          })}
          {!folders.length && !files.length && <li className="py-6 text-sm text-muted">{q ? "Nothing matches." : "This folder is empty."}</li>}
        </ul>
      )}
    </Explorer>
  );
}

const NewChip = ({ on }: { on?: boolean }) => on ? <span className="chip ml-1.5 bg-amber-100 align-middle text-[10.5px] text-amber-800">New</span> : null;

type Item = { key: string; new?: boolean; edited?: boolean; own?: boolean; fields: Record<string, string>; note?: string };
type Box = { id: string; section: string; name: string; items: Item[]; kind?: string; hint: string };
const FIELD_LABEL: Record<string, string> = { situation: "The situation", action: "What you did (after “I”)", result: "The result (after “and”)", claim: "The pattern", shown_as: "How a letter shows it", text: "" };

/** What Visaly knows, in the same two panes: questions for the candidate first, then facts by
 * kind, then stories, strengths, reasons and patterns. Every item can be changed or removed. */
function KnowledgeView({ kb, reload }: { kb?: Knowledge | null; reload: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [onlyNew, setOnlyNew] = useState(false);
  const toast = useToast();
  if (!kb) return <div className="card grid h-48 place-items-center"><Spinner /></div>;
  if (!kb.built) return <div className="card p-6 text-sm text-muted">Nothing organised yet. Add your files, then press Update what Visaly knows.</div>;
  async function confirmAll() { await api("/knowledge/confirm", {}); toast("Confirmed: Visaly writes from this now. Your strategy page can be built from it."); reload(); }
  const factBox = (k: string): Box => ({
    id: `facts:${k}`, section: "facts", kind: k, name: FACT_LABEL[k] ?? k[0].toUpperCase() + k.slice(1),
    hint: "Each line points back to the file it came from.",
    items: (kb.facts?.[k] ?? []).map((f) => ({ key: f.key!, new: f.new, edited: f.edited, own: f.own, fields: { text: f.text }, note: f.own ? "your own words" : f.source?.replace(/\.(pdf|docx|txt|md)$/i, "") })),
  });
  const factBoxes = [...FACT_ORDER, ...Object.keys(kb.facts ?? {}).filter((k) => !FACT_ORDER.includes(k))].filter((k) => kb.facts?.[k]?.length).map(factBox);
  const aboutBoxes: Box[] = [
    { id: "stories", section: "stories", name: "Stories", hint: "Situation, what you did, the result: used for letters and interview answers.",
      items: (kb.stories ?? []).map((s) => ({ key: s.key!, new: s.new, fields: { situation: s.situation, action: s.action, result: s.result } })) },
    { id: "values", section: "values", name: "Strengths", hint: "What you bring, each finishing the sentence “I bring …”.",
      items: (kb.values ?? []).map((v) => ({ key: v.key!, new: v.new, fields: { text: v.text }, note: v.families.join(", ") })) },
    { id: "motivation", section: "motivation", name: "Why you want the work", hint: "Lines your letters use, matched to words in the job ad.",
      items: (kb.motivation ?? []).map((m) => ({ key: m.key!, new: m.new, fields: { text: m.text }, note: m.when.length ? `Used for: ${m.when.join(", ")}` : "Used by default" })) },
    { id: "inferences", section: "inferences", name: "Patterns", hint: "What your record shows, and how a letter shows it with facts instead of claims.",
      items: (kb.inferences ?? []).map((x) => ({ key: x.key!, new: x.new, fields: { claim: x.claim, shown_as: x.shown_as } })) },
  ].filter((b) => b.items.length);
  const questions = (kb.gaps ?? []).filter((g) => !g.answer).length;
  const current = open ?? (questions ? "questions" : factBoxes[0]?.id ?? "questions");
  const box = [...factBoxes, ...aboutBoxes].find((b) => b.id === current);
  const shown = (box?.items ?? []).filter((i) => !onlyNew || i.new);
  const row = (b: Box) => <NavRow key={b.id} on={current === b.id} name={b.name} count={b.items.length} dot={b.items.some((i) => i.new)} onClick={() => { setOpen(b.id); setOnlyNew(false); }} />;
  const nav = <>
    <NavRow on={current === "questions"} warn={questions > 0} name="Questions for you" count={questions || undefined}
      icon={<HelpCircle className={`size-4 shrink-0 ${current === "questions" ? "text-white" : questions ? "text-amber-600" : "text-teal"}`} />} onClick={() => setOpen("questions")} />
    <NavLabel>Facts</NavLabel>
    {factBoxes.map(row)}
    <NavLabel>About you</NavLabel>
    {aboutBoxes.map(row)}
  </>;
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-3 text-sm">
        {kb.confirmed && !kb.unconfirmed
          ? <span className="chip bg-emerald-50 text-emerald-700"><Check className="size-3" />Confirmed: Visaly writes from all of this</span>
          : <>
            <span className="flex items-center gap-1.5 text-amber-800"><AlertTriangle className="size-4" />{kb.unconfirmed ? `${kb.unconfirmed} new items are` : "This is"} not used for writing until you confirm. Folders with new items have a dot.</span>
            <button onClick={confirmAll} className="btn btn-primary h-8"><Check className="size-4" />Confirm {kb.unconfirmed ? `${kb.unconfirmed} new items` : "it"}</button>
          </>}
      </div>
      <Explorer nav={nav}>
        {current === "questions" ? (
          <>
            <h2 className="mb-1 flex items-center gap-2 font-semibold"><HelpCircle className="size-4 text-amber-600" />Questions for you</h2>
            <Gaps kb={kb} reload={reload} bare />
          </>
        ) : box && (
          <>
            <div className="mb-3 flex flex-wrap items-start gap-3">
              <div className="min-w-0 flex-1">
                <h2 className="flex items-center gap-2 font-semibold"><BookOpen className="size-4 text-teal" />{box.name}</h2>
                <p className="mt-0.5 text-xs text-muted">{box.hint} Hover over a line to change or remove it.</p>
              </div>
              {box.items.some((i) => i.new) && <label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={onlyNew} onChange={(e) => setOnlyNew(e.target.checked)} />Only new</label>}
            </div>
            <ul className="space-y-0.5">
              {shown.map((item) => <ItemRow key={item.key} box={box} item={item} reload={reload} />)}
              {!shown.length && <li className="py-3 text-sm text-muted">Nothing new here.</li>}
            </ul>
            {box.section === "facts" && <AddFact kind={box.kind!} reload={reload} />}
          </>
        )}
      </Explorer>
    </>
  );
}

function ItemRow({ box, item, reload }: { box: Box; item: Item; reload: () => void }) {
  const [draft, setDraft] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  async function send(body: object, done: string) {
    setBusy(true);
    try { await api("/knowledge/edit", { section: box.section, key: item.key, ...body }); toast(done); setDraft(null); reload(); }
    catch (e) { toast((e as Error).message, "error"); }
    finally { setBusy(false); }
  }
  const names = Object.keys(item.fields);
  if (draft) return (
    <li className="rounded-xl bg-white/80 p-3 ring-1 ring-inset ring-teal/30">
      {names.map((f) => (
        <label key={f} className="mb-2 block text-xs text-muted">{FIELD_LABEL[f]}
          <textarea value={draft[f] ?? ""} onChange={(e) => setDraft({ ...draft, [f]: e.target.value })} rows={f === "text" ? 3 : 2} className="input mt-1 h-auto py-2 text-sm text-ink" autoFocus={f === names[0]} />
        </label>
      ))}
      <div className="flex gap-2">
        <button disabled={busy} onClick={() => send({ change: draft }, "Saved. Visaly writes from your version, and keeps it after updates.")} className="btn btn-primary h-8">Save</button>
        <button disabled={busy} onClick={() => setDraft(null)} className="btn btn-ghost h-8">Cancel</button>
      </div>
    </li>
  );
  return (
    <li className="group flex items-start gap-2 rounded-xl px-2 py-2 hover:bg-canvas">
      <div className="min-w-0 flex-1 text-sm leading-relaxed">
        {box.section === "stories" ? <><p>{item.fields.situation}</p><p className="mt-1">I {item.fields.action}</p><p className="mt-1 font-medium">{item.fields.result}</p></>
          : box.section === "inferences" ? <><b className="font-medium">{item.fields.claim}</b><span className="block text-muted">Shown as: {item.fields.shown_as}</span></>
          : box.section === "motivation" ? <>“{item.fields.text}”</> : item.fields.text}
        <NewChip on={item.new} />
        {item.edited && <span className="chip ml-1.5 bg-sky-50 align-middle text-[10.5px] text-sky-800">Changed by you</span>}
        {item.note && <span className="block text-[11px] text-faint">{item.note}</span>}
      </div>
      <div className="flex shrink-0 gap-1 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
        <button onClick={() => setDraft({ ...item.fields })} aria-label="Change" className="rounded p-1 text-faint hover:text-teal-700"><Pencil className="size-3.5" /></button>
        <button onClick={() => confirm("Remove this? Visaly will stop using it, also after updates.") && send({ delete: true }, "Removed.")} aria-label="Remove" className="rounded p-1 text-faint hover:text-rose-600"><Trash2 className="size-3.5" /></button>
      </div>
    </li>
  );
}

function AddFact({ kind, reload }: { kind: string; reload: () => void }) {
  const [text, setText] = useState("");
  const toast = useToast();
  async function add() {
    try { await api("/knowledge/add", { type: kind, text }); setText(""); toast("Added in your own words."); reload(); }
    catch (e) { toast((e as Error).message, "error"); }
  }
  return (
    <div className="mt-3 flex gap-2 border-t border-line/60 pt-3">
      <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && text.trim() && add()} className="input" placeholder="Add something no document shows, as one full sentence…" />
      <button onClick={add} disabled={!text.trim()} className="btn btn-ghost shrink-0"><Plus className="size-4" />Add</button>
    </div>
  );
}

function Gaps({ kb, reload, bare }: { kb: Knowledge; reload: () => void; bare?: boolean }) {
  const [own, setOwn] = useState("");
  const gaps = [...(kb.gaps ?? [])].sort((a, b) => Number(!!a.answer) - Number(!!b.answer));
  return (
    <div className={bare ? "" : "card p-5"}>
      {!bare && <h2 className="flex items-center gap-2 font-semibold"><HelpCircle className="size-4 text-teal" />Questions your documents don't answer</h2>}
      <p className="mt-0.5 text-sm text-muted">Answers go in as your own words. The more specific (figures, names, results), the less generic the letters.</p>
      <ul className="mt-3 space-y-3">
        {gaps.map((g) => <GapRow key={g.question} question={g.question} answer={g.answer} onSaved={reload} />)}
        <li>
          <input value={own} onChange={(e) => setOwn(e.target.value)} className="input" placeholder="Something else Visaly should know? Write the question or topic…" />
          {own.trim().length > 3 && <div className="mt-2"><GapRow question={own.trim()} onSaved={() => { setOwn(""); reload(); }} bare /></div>}
        </li>
      </ul>
    </div>
  );
}

function GapRow({ question, answer, onSaved, bare }: { question: string; answer?: string | null; onSaved: () => void; bare?: boolean }) {
  const [text, setText] = useState("");
  const toast = useToast();
  async function save() {
    try { await api("/knowledge/gap", { question, answer: text }); setText(""); toast("Saved. It's used from the next update."); onSaved(); }
    catch (e) { toast((e as Error).message, "error"); }
  }
  return (
    <li className="list-none">
      {!bare && <div className="text-sm font-medium">{question}</div>}
      {answer ? <p className="mt-1 rounded-lg bg-emerald-50/70 px-3 py-2 text-sm text-emerald-900">{answer}</p> : (
        <div className="mt-1.5 flex gap-2">
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} className="input h-auto py-2" placeholder="Your answer" />
          <button onClick={save} disabled={!text.trim()} className="btn btn-ghost self-end">Save</button>
        </div>
      )}
    </li>
  );
}
