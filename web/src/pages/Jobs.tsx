import {
  Bookmark, BookmarkCheck, EyeOff, ExternalLink, Globe, Link2, MapPin, RefreshCw, Search, Sparkles, Wand2, X,
} from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ago, api, useApi, type Job } from "../api";
import { Empty, PageHeader, RouteBadge, Spinner, StatusBadge, flag, useToast } from "../components/ui";
import { useYourTurn } from "./Run";
import Desk from "../components/Desk";
import Submitted, { useSent } from "../components/Submitted";
import Batches from "../components/Batches";
import { FlowCard } from "../components/Flow";

type Group = { country: string | null; name: string; total: number; programme: number; register: number; ad: number };
type JobList = { total: number; jobs: Job[]; countries: string[]; groups: Group[]; categories: Record<string, string>; since: string | null };
const CATEGORY_SHORT: Record<string, string> = { sales: "Sales & BD", delivery: "Project & delivery", customer_success: "Customer success", coordination: "Coordination" };
type Detail = Job & { description: string; sponsorship_detail: any; prepared: { job_id: string; app_id: string | null; state: string | null } | null };
type Source = { id: string; label: string; key: boolean; ready: boolean };

const TIERS = [
  { v: 0, label: "Any visa signal" }, { v: 2, label: "Immigration programme" },
  { v: 3, label: "Offers sponsorship or better" }, { v: 4, label: "Licensed sponsor or better" },
];

export default function Jobs() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const [text, setText] = useState(q);
  const tier = Number(params.get("tier") ?? 0);
  const remote = params.get("remote") === "1";
  const family = params.get("mine") !== "0";
  const view = params.get("view") ?? "all";
  const country = params.get("country") ?? "";
  const category = params.get("category") ?? "";
  const collar = params.get("collar") ?? "";
  const [selected, setSelected] = useState<string | null>(null);
  const [limit, setLimit] = useState(60);
  const [finder, setFinder] = useState(false);
  const tab = ["desk", "submitted"].includes(params.get("tab") ?? "") ? params.get("tab")! : "find";
  const yours = useYourTurn();
  const { sent } = useSent(15000);
  useEffect(() => { if (window.location.hash === "#progress") { window.history.replaceState(null, "", "/jobs?tab=desk"); set("tab", "desk"); } }, []); // eslint-disable-line
  useEffect(() => { window.scrollTo({ top: 0 }); }, [tab]);

  const path = useMemo(() => {
    const p = new URLSearchParams({ q, tier: String(tier), remote: String(remote), family: String(family && collar !== "blue"), blue: String(family), collar, view, country, category, limit: String(limit) });
    return `/jobs?${p}`;
  }, [q, tier, remote, family, view, country, category, collar, limit]);
  const { data, loading, reload } = useApi<JobList>(path, 15000);

  function set(key: string, value: string | null) {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(key); else next.set(key, value);
    setParams(next, { replace: true });
  }
  useEffect(() => { const t = setTimeout(() => { if (text !== q) set("q", text); }, 300); return () => clearTimeout(t); }, [text]); // eslint-disable-line
  useEffect(() => { if (!selected && data?.jobs.length && window.innerWidth >= 1024) setSelected(data.jobs[0].id); }, [data]); // eslint-disable-line

  return (
    <div>
      <PageHeader title="Jobs" sub="Once a day Visaly finds your jobs. You press Apply, and submit the few that need your own click."
        actions={tab === "find" ? <button onClick={() => setFinder((f) => !f)} className="btn btn-ghost"><Sparkles className="size-4" />Search a site or keyword</button> : undefined} />
      <div role="tablist" aria-label="Jobs" className="mb-7 inline-flex max-w-full gap-1 overflow-x-auto rounded-2xl bg-canvas p-1 ring-1 ring-inset ring-line">
        {([["find", "Find jobs", 0, ""], ["desk", "Application desk", yours, "bg-amber-400 text-deep"], ["submitted", "Submitted", sent.length, "bg-emerald-100 text-emerald-800"]] as const).map(([key, label, count, tone]) => (
          <button key={key} role="tab" aria-selected={tab === key} onClick={() => set("tab", key === "find" ? null : key)}
            className={`flex h-10 shrink-0 items-center gap-2 rounded-xl px-4 text-sm font-semibold transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-teal-600 ${tab === key ? "bg-white text-ink shadow-sm" : "text-muted hover:text-ink"}`}>
            {label}{count > 0 && <span className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${tone}`}>{count}</span>}
          </button>
        ))}
      </div>
      {tab === "desk" && <Desk />}
      {tab === "submitted" && <Submitted />}
      {tab === "find" && <>
      <FlowCard onFound={reload} />
      <Batches onStarted={() => { reload(); set("tab", "desk"); }} />
      <h2 className="mb-3 text-sm font-semibold text-ink/70">{data ? `${data.total.toLocaleString()} open jobs found${data.since ? ` since ${ago(data.since)}` : ""}` : "Loading jobs…"}</h2>

      {finder && <Finder initial={q} onDone={() => { setFinder(false); setTimeout(reload, 1500); }} />}

      <div className="mb-5 flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1">
          <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Title, company, city or skill" className="input pl-9" />
        </div>
        <select value={tier} onChange={(e) => set("tier", e.target.value === "0" ? null : e.target.value)} className="input w-auto">
          {TIERS.map((t) => <option key={t.v} value={t.v}>{t.label}</option>)}
        </select>
        <select value={category} onChange={(e) => set("category", e.target.value)} className="input w-auto">
          <option value="">All my categories</option>
          {Object.keys(CATEGORY_SHORT).map((c) => <option key={c} value={c}>{CATEGORY_SHORT[c]}</option>)}
        </select>
        <select value={collar} onChange={(e) => set("collar", e.target.value || null)} className="input w-auto" aria-label="Kind of job">
          <option value="">White and blue collar</option>
          <option value="white">Your roles (white collar)</option>
          <option value="blue">Blue collar</option>
        </select>
        <Toggle on={remote} onClick={() => set("remote", remote ? null : "1")}>Remote</Toggle>
        <Toggle on={family} onClick={() => set("mine", family ? "0" : null)}>My roles</Toggle>
        <div className="ml-auto flex rounded-xl bg-canvas p-0.5 ring-1 ring-inset ring-line">
          {["all", "saved", "hidden"].map((v) => (
            <button key={v} onClick={() => set("view", v === "all" ? null : v)}
              className={`rounded-[10px] px-3 py-1.5 text-xs font-semibold capitalize transition ${view === v ? "bg-white text-ink shadow-sm" : "text-muted hover:text-ink"}`}>{v}</button>
          ))}
        </div>
      </div>

      {data?.groups?.length ? <CountryTabs groups={data.groups} active={country} onPick={(c) => set("country", c)} /> : null}

      {loading && !data ? <div className="grid h-64 place-items-center"><Spinner /></div> :
        !data?.jobs.length ? <Empty title="No jobs match" action={<button onClick={() => setFinder(true)} className="btn btn-primary"><Sparkles className="size-4" />Search the internet</button>}>Try fewer filters, or search more job sources.</Empty> : (
          <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <div className="space-y-3">
              {data.jobs.map((j, i) => (
                <div key={j.id}>
                {!country && (i === 0 || data.jobs[i - 1].country !== j.country) && (
                  <div className="flex items-baseline justify-between px-1 pb-1 pt-3 first:pt-0">
                    <h3 className="flex items-center gap-2 text-[15px] font-semibold"><span aria-hidden>{flag(j.country)}</span>{j.country_name}</h3>
                    <span className="text-[11px] text-faint">{data.groups.find((g) => g.country === j.country)?.total ?? ""} jobs</span>
                  </div>
                )}
                <JobCard job={j} active={selected === j.id} onPick={() => setSelected(j.id)} />
                </div>
              ))}
              {data.total > data.jobs.length && <button onClick={() => setLimit((l) => l + 60)} className="btn btn-ghost w-full">Show more ({data.total - data.jobs.length} left)</button>}
            </div>
            <div className="lg:sticky lg:top-6 lg:self-start">
              {selected ? <JobDetail id={selected} onChange={reload} onClose={() => setSelected(null)} /> :
                <div className="card hidden h-64 place-items-center text-sm text-muted lg:grid">Select a job</div>}
            </div>
          </div>
        )}
      </>}
    </div>
  );
}


/** One job: who and where at a glance, the visa route as the coloured edge and badge. */
const ROUTE_TONE: Record<Job["route_kind"], { dot: string; text: string; glow: string }> = {
  programme: { dot: "bg-emerald-500", text: "text-emerald-700", glow: "16 185 129" },
  register: { dot: "bg-sky-500", text: "text-sky-700", glow: "14 165 233" },
  ad: { dot: "bg-violet-500", text: "text-violet-700", glow: "139 92 246" },
  none: { dot: "bg-slate-300", text: "text-slate-500", glow: "100 116 139" },
};

const day = (iso?: string | null) => iso ? new Date(iso.length === 10 ? iso + "T12:00:00" : iso).toLocaleDateString([], { day: "numeric", month: "short" }) : "";
const closing = (iso?: string | null) => !!iso && new Date(iso + "T23:59:59").getTime() - Date.now() < 5 * 86_400_000;

function JobCard({ job: j, active, onPick }: { job: Job; active: boolean; onPick: () => void }) {
  const city = (j.location || "").split(/[,·|]|\s[-–]\s/).map((s) => s.trim())
    .find((s) => s && s.toLowerCase() !== j.country_name.toLowerCase() && !/^remote/i.test(s)) ?? "";
  const tone = ROUTE_TONE[j.route_kind] ?? ROUTE_TONE.none;
  return (
    <button onClick={onPick} aria-pressed={active} style={{ "--glow": tone.glow } as React.CSSProperties}
      className={`job-card group relative block w-full text-left ${active ? "is-active" : ""}`}>
      <div className="flex items-start gap-3.5 p-4 pb-3.5">
        <div className="job-mark grid size-11 shrink-0 place-items-center rounded-[14px] text-[15px] font-semibold text-ink/80">{j.company[0]}</div>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <h3 className="line-clamp-2 text-[15px] font-semibold leading-snug tracking-[-0.01em]">{j.title}</h3>
            {j.saved === "saved" ? <BookmarkCheck className="mt-0.5 size-4 shrink-0 text-teal-600" /> : <span className="shrink-0 pt-0.5 text-[11.5px] tabular-nums text-faint">{ago(j.first_seen)}</span>}
          </div>
          <div className="mt-1 flex min-w-0 items-center gap-1.5 text-[13px] text-muted">
            <span className="truncate">{j.company}</span>
            <span className="text-black/15">/</span>
            <span aria-hidden className="text-[12px]">{flag(j.country)}</span>
            <span className="truncate">{j.remote && !city ? "Remote" : city || j.country_name}</span>
          </div>
        </div>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-0.5 px-4 pb-2.5 pl-[70px] text-[11.5px] text-faint">
        <span>Posted {j.posted_at ? day(j.posted_at) : "date not given"}</span>
        <span className={closing(j.closes_at) ? "font-medium text-amber-700" : ""}>{j.closes_at ? `Closes ${day(j.closes_at)}` : "No closing date"}</span>
        <span>Found {day(j.first_seen)}</span>
      </div>
      <div className="flex items-center gap-3 border-t border-black/[.05] px-4 py-2.5 text-[12px]">
        <span className={`flex min-w-0 items-center gap-2 font-medium ${tone.text}`} title={j.tier_label}>
          <span className={`size-1.5 shrink-0 rounded-full ${tone.dot}`} /><span className="truncate">{j.tier_label}</span>
        </span>
        <span className="ml-auto flex shrink-0 items-center gap-2 text-faint">
          {j.remote && <span>Remote</span>}
          {j.collar === "blue" ? <span className="chip bg-amber-50 text-amber-800">Blue collar</span>
            : j.category ? <span className="chip bg-sky-50 text-sky-800">{CATEGORY_SHORT[j.category]}</span> : null}
        </span>
      </div>
    </button>
  );
}

function CountryTabs({ groups, active, onPick }: { groups: Group[]; active: string; onPick: (c: string | null) => void }) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [ink, setInk] = useState({ left: 0, width: 0 });
  const all = groups.reduce((n, g) => n + g.total, 0);
  const tabs = [{ key: "", label: "All countries", total: all, flagged: null as string | null }, ...groups.map((g) => ({ key: g.country ?? "", label: g.name, total: g.total, flagged: g.country }))];
  useLayoutEffect(() => {
    const el = refs.current[active];
    if (el) setInk({ left: el.offsetLeft, width: el.offsetWidth });
  }, [active, groups.length]);
  const g = groups.find((x) => x.country === active);
  const visa = (x: Group) => x.programme + x.register + x.ad;
  const parts = g ? [
    g.programme && `${g.programme} through an immigration program`,
    g.register && `${g.register} at employers on the official sponsor list`,
    g.ad && `${g.ad} where the ad offers sponsorship`,
  ].filter(Boolean) : [];
  return (
    <div className="mb-5">
      <div role="tablist" aria-label="Countries" className="scroll-thin relative flex gap-1 overflow-x-auto border-b border-line">
        {tabs.map((tab) => (
          <button key={tab.key} role="tab" aria-selected={active === tab.key} ref={(el) => { refs.current[tab.key] = el; }}
            onClick={() => onPick(tab.key || null)}
            className={`flex shrink-0 items-center gap-2 px-3 pb-3 pt-1 text-[14px] font-medium transition ${active === tab.key ? "text-ink" : "text-muted hover:text-ink"}`}>
            {tab.flagged ? <span className="text-[19px] leading-none" title={tab.label}>{flag(tab.flagged, true)}</span> : tab.label}
            <span className={`rounded-full px-1.5 py-px text-[11.5px] font-semibold tabular-nums ${active === tab.key ? "bg-teal-600 text-white" : "bg-black/[.05] text-muted"}`}>{tab.total}</span>
          </button>
        ))}
        <span className="tab-ink absolute bottom-[-1px] left-0 h-[2px] rounded-full bg-gradient-to-r from-emerald-400 to-sky-500" style={{ transform: `translateX(${ink.left}px)`, width: ink.width }} />
      </div>
      <p className="mt-3 text-[13.5px] text-muted">
        {g ? (visa(g) ? <>Of {g.total} jobs in {g.name}, {parts.join(", ")}.</> : g.total ? <>{g.total} jobs in {g.name}, none with a visa route yet.{g.country === "FR" || g.country === "IT" ? " There's no official sponsor list here, so only ads that offer sponsorship count." : ""}</> : <>No jobs in {g.name} yet.</>)
          : <>{all} jobs across your six countries, {groups.reduce((n, x) => n + visa(x), 0)} with a visa route. Best routes first in each country.</>}
      </p>
    </div>
  );
}

function Toggle({ on, onClick, children }: { on: boolean; onClick: () => void; children: React.ReactNode }) {
  return <button onClick={onClick} className={`h-10 rounded-xl border px-3 text-xs font-semibold transition ${on ? "border-teal/40 bg-teal-50 text-teal-800" : "border-line bg-white text-muted hover:text-ink"}`}>{children}</button>;
}

function Finder({ initial, onDone }: { initial: string; onDone: () => void }) {
  const { data: sources } = useApi<Source[]>("/sources");
  const [query, setQuery] = useState(initial);
  const [picked, setPicked] = useState<string[]>(["arbeitnow", "jobtech", "adzuna"]);
  const [url, setUrl] = useState("");
  const toast = useToast();
  async function run(e: React.FormEvent) {
    e.preventDefault();
    await api("/search", { query, sources: picked.filter((p) => sources?.find((s) => s.id === p)?.ready) });
    toast("Searching. Results appear here as they arrive."); onDone();
  }
  async function careers(e: React.FormEvent) {
    e.preventDefault();
    try { await api("/careers", { url }); toast("Reading that careers page…"); setUrl(""); onDone(); }
    catch (err) { toast((err as Error).message, "error"); }
  }
  return (
    <div className="card fade-in relative mb-4 overflow-hidden p-5">
      <div className="relative grid gap-5 md:grid-cols-[1.3fr_1fr]">
        <form onSubmit={run}>
          <div className="label mb-2">Search job sources</div>
          <div className="flex gap-2">
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. project manager" className="input" />
            <button className="btn btn-primary h-10"><Search className="size-4" />Search</button>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {sources?.map((s) => (
              <label key={s.id} className={`flex cursor-pointer items-center gap-2 rounded-xl border px-3 py-2 text-xs font-medium transition ${!s.ready ? "opacity-50" : picked.includes(s.id) ? "border-teal/40 bg-teal-50/70" : "border-line bg-white"}`}>
                <input type="checkbox" disabled={!s.ready} checked={picked.includes(s.id) && s.ready} onChange={() => setPicked((p) => p.includes(s.id) ? p.filter((x) => x !== s.id) : [...p, s.id])} className="accent-teal-600" />
                {s.label}
              </label>
            ))}
          </div>
          <p className="mt-2 text-[11px] text-faint">Employer job boards (Greenhouse, Lever, Ashby…) and official sponsor lists are also checked in the daily run. LinkedIn and Indeed are deliberately not scraped.</p>
        </form>
        <form onSubmit={careers}>
          <div className="label mb-2">Add a company's careers page</div>
          <div className="flex gap-2">
            <div className="relative flex-1"><Link2 className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
              <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://company.com/careers" className="input pl-9" /></div>
            <button className="btn btn-ghost h-10"><Globe className="size-4" />Read</button>
          </div>
          <p className="mt-2 text-[11px] text-faint">Visaly reads the job data careers sites publish for search engines, then checks visa signals for each posting.</p>
        </form>
      </div>
    </div>
  );
}

function JobDetail({ id, onChange, onClose }: { id: string; onChange: () => void; onClose: () => void }) {
  const { data, loading, reload } = useApi<Detail>(`/jobs/${id}`);
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (loading && !data) return <div className="card grid h-64 place-items-center"><Spinner /></div>;
  if (!data) return null;
  const s = data.sponsorship_detail || {};

  async function mark(state: string | null) {
    await api(`/jobs/${id}/mark`, { state }); reload(); onChange();
    toast(state === "saved" ? "Saved to your shortlist" : state === "hidden" ? "Hidden" : "Removed");
  }
  async function prepare() {
    setBusy(true);
    try { await api(`/jobs/${id}/prepare`, {}); toast("Reading the ad. This takes about a minute."); }
    catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  }

  return (
    <article className="card fade-in overflow-hidden">
      <div className="relative border-b border-line p-5">
        <div className="relative flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <h2 className="text-lg font-bold leading-snug tracking-tight">{data.title}</h2>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
              <span className="font-medium text-ink">{data.company}</span>
              <span className="inline-flex items-center gap-1"><MapPin className="size-3.5" />{data.location || "Not stated"}</span>
              <span className="text-xs">via {data.source}</span>
            </div>
          </div>
          <button onClick={onClose} className="btn btn-quiet size-8 px-0 lg:hidden"><X className="size-4" /></button>
        </div>
        <div className="relative mt-4 rounded-xl bg-gradient-to-r from-emerald-50/80 to-blue-50/80 p-3 ring-1 ring-inset ring-teal-100">
          <div className="flex flex-wrap items-center gap-2"><RouteBadge tier={data.tier} label={data.tier_label} /><span className="chip bg-white/70 text-muted">{data.country_name}</span>{data.remote && <span className="chip bg-violet-50 text-violet-700">Remote</span>}</div>
          <Evidence s={s} label={data.tier_label} />
        </div>
        <div className="relative mt-4 flex flex-wrap gap-2">
          {data.prepared?.app_id ? (
            <Link to={`/applications/${data.prepared.app_id}`} className="btn btn-primary"><Wand2 className="size-4" />Open application <StatusBadge status={data.prepared.state ?? ""} /></Link>
          ) : (
            <button onClick={prepare} disabled={busy} className="btn btn-primary">{busy ? <Spinner className="size-4 text-white" /> : <Wand2 className="size-4" />}Prepare application</button>
          )}
          {data.saved === "saved" ? <button onClick={() => mark(null)} className="btn btn-ghost"><BookmarkCheck className="size-4 text-teal" />Saved</button> :
            <button onClick={() => mark("saved")} className="btn btn-ghost"><Bookmark className="size-4" />Save</button>}
          <button onClick={() => mark(data.saved === "hidden" ? null : "hidden")} className="btn btn-ghost"><EyeOff className="size-4" />{data.saved === "hidden" ? "Unhide" : "Hide"}</button>
          <a href={data.url} target="_blank" rel="noreferrer" className="btn btn-quiet"><ExternalLink className="size-4" />Posting</a>
          <button onClick={reload} className="btn btn-quiet size-9 px-0" title="Refresh"><RefreshCw className="size-4" /></button>
        </div>
      </div>
      <div className="scroll-thin max-h-[60vh] overflow-y-auto whitespace-pre-line p-5 text-[13.5px] leading-relaxed text-ink/85">{data.description || "No description."}</div>
    </article>
  );
}

function Evidence({ s, label }: { s: any; label: string }) {
  const e = s.evidence;
  if (typeof e === "string") return <p className="mt-1.5 text-xs leading-relaxed text-muted">The ad says: “{e.slice(0, 220)}”</p>;
  if (e && typeof e === "object") return (
    <p className="mt-1.5 text-xs leading-relaxed text-muted">
      {e.employer ? <><strong className="font-semibold text-ink">{e.employer}</strong> is on </> : "Listed on "}
      {e.source ? <a className="text-teal-700 underline underline-offset-2" href={e.source} target="_blank" rel="noreferrer">{e.name || "an official list"}</a> : "an official list"}
      {e.checked ? `, checked ${e.checked}` : ""}.
    </p>
  );
  return <p className="mt-1.5 text-xs leading-relaxed text-muted">{label}.</p>;
}
