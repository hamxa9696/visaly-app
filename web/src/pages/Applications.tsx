import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { ago, useApi } from "../api";
import { Empty, PageHeader, Spinner, StatusBadge } from "../components/ui";

type App = {
  application_id: string; title: string; company: string; status: string; updated_at: string | null;
  job_id: string | null; park_reason: string | null; country: string | null; url: string | null;
  section: "you" | "now" | "queue" | "sent" | "closed"; line: string | null;
};

const SECTIONS: { key: App["section"]; title: string; sub: string; dot: string }[] = [
  { key: "sent", title: "Sent", sub: "Reached the employer. Replies and interviews show here.", dot: "bg-emerald-500" },
  { key: "you", title: "Needs you", sub: "Visaly stopped and can't go on without you. Open one to see exactly what to do.", dot: "bg-amber-500" },
  { key: "now", title: "Sending now", sub: "Being filled in and sent at this moment.", dot: "bg-sky-500 animate-pulse" },
  { key: "queue", title: "In the queue", sub: "Not sent yet. Waiting to be written or to be sent, in this order.", dot: "bg-slate-400" },
  { key: "closed", title: "Closed", sub: "Rejected, withdrawn or dropped.", dot: "bg-slate-300" },
];

export default function Applications() {
  const { data, loading } = useApi<{ applications: App[] }>("/applications", 8000);
  if (loading && !data) return <div className="grid h-64 place-items-center"><Spinner /></div>;
  const apps = data?.applications ?? [];
  const of = (k: App["section"]) => apps.filter((a) => a.section === k);

  return (
    <div className="max-w-4xl">
      <PageHeader title="Sent" sub={`Every application: what was sent, the CV, the letter, the answers and the log.${apps.length ? ` ${of("sent").length + of("closed").filter((a) => a.status === "rejected").length} sent in all: ${of("sent").length} waiting or answered, ${of("closed").filter((a) => a.status === "rejected").length} turned down (under Closed, with the jobs you declined).` : ""}`} />
      <nav className="mb-6 flex flex-wrap gap-2" aria-label="Sections">
        {SECTIONS.map((s) => (
          <a key={s.key} href={`#${s.key}`} className="glass-pill flex items-center gap-2 px-3.5 py-1.5 text-sm">
            <span className={`size-2 rounded-full ${s.dot}`} />{s.title}<b className="tabular-nums">{of(s.key).length}</b>
          </a>
        ))}
      </nav>
      {apps.length === 0 && <Empty title="No applications yet">Go to Jobs, press Apply to these jobs, and they show up here.</Empty>}
      {SECTIONS.map((s) => {
        const rows = of(s.key);
        if (!rows.length) return null;
        return (
          <section key={s.key} id={s.key} className="mb-7 scroll-mt-6">
            <h2 className="flex items-center gap-2 font-semibold"><span className={`size-2 rounded-full ${s.dot}`} />{s.title} <span className="font-normal text-muted">{rows.length}</span></h2>
            <p className="mb-2.5 text-sm text-muted">{s.sub}</p>
            <div className="card divide-y divide-line overflow-hidden">
              {rows.map((a) => (
                <Link key={a.application_id} to={`/applications/${a.application_id}`} className="group flex items-center gap-4 px-5 py-3.5 transition hover:bg-canvas">
                  <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-emerald-50 to-blue-50 text-sm font-bold text-teal-700 ring-1 ring-inset ring-teal-100">{a.company[0]}</div>
                  <div className="min-w-0 flex-1">
                    <div title={a.title} className="truncate text-sm font-semibold">{a.title}</div>
                    <div className="truncate text-xs text-muted">{a.company}{a.country ? `, ${a.country}` : ""}</div>
                    {a.line && <div className={`mt-0.5 truncate text-xs ${s.key === "you" ? "text-amber-700" : "text-faint"}`}>{a.line}</div>}
                  </div>
                  <span className="hidden text-[11px] text-faint sm:block">{ago(a.updated_at)}</span>
                  {(s.key === "sent" || s.key === "closed") && <StatusBadge status={a.status} />}
                  <ArrowRight className="size-4 text-faint transition group-hover:translate-x-0.5 group-hover:text-teal" />
                </Link>
              ))}
            </div>
          </section>
        );
      })}
    </div>
  );
}
