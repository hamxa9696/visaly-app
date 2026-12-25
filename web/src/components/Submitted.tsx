import { ArrowRight } from "lucide-react";
import { Link } from "react-router-dom";
import { ago, useApi } from "../api";
import { Empty, Spinner, StatusBadge, flag } from "./ui";

export type SentApp = {
  application_id: string; title: string; company: string; status: string; updated_at: string | null;
  country: string | null; section: string; line: string | null;
  sent_how?: "email" | "form" | "you" | null; sent_to?: string | null;
};

export const useSent = (every = 8000) => {
  const { data, loading } = useApi<{ applications: SentApp[] }>("/applications", every);
  return { sent: (data?.applications ?? []).filter((a) => a.section === "sent"), loading: loading && !data };
};

/** Every application that reached an employer, newest first. */
export default function Submitted() {
  const { sent, loading } = useSent();
  if (loading) return <div className="grid h-64 place-items-center"><Spinner /></div>;
  if (!sent.length) return <Empty title="Nothing submitted yet">Applications show here once they are sent: on the employer's form, by email, or by you.</Empty>;
  const rows = [...sent].sort((a, b) => (b.updated_at ?? "").localeCompare(a.updated_at ?? ""));
  return (
    <section>
      <div className="mb-4">
        <h2 className="text-lg font-semibold tracking-[-0.01em]">{rows.length} submitted {rows.length === 1 ? "application" : "applications"}</h2>
        <p className="text-sm text-muted">Sent by Visaly on the employer's form or by email (with your consent to send by email), or sent by you. Open one for the CV, the letter and what was sent.</p>
      </div>
      <div className="card divide-y divide-line overflow-hidden">
        {rows.map((a) => (
          <Link key={a.application_id} to={`/applications/${a.application_id}`} className="group flex items-center gap-4 px-5 py-4 transition hover:bg-canvas">
            <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-emerald-50 text-sm font-bold text-emerald-700 ring-1 ring-inset ring-emerald-100">{a.company[0]}</div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-semibold">{a.title}</div>
              <div className="truncate text-xs text-muted">{a.country ? <span aria-hidden className="mr-1.5">{flag(a.country)}</span> : null}{a.company}
                {a.sent_how && <span className="ml-1.5 text-faint">· {a.sent_how === "email" ? `Emailed by Visaly${a.sent_to ? ` to ${a.sent_to}` : ""}` : a.sent_how === "you" ? "Sent by you" : "Sent by Visaly on their form"}</span>}</div>
            </div>
            <span className="hidden text-xs text-faint sm:block">{ago(a.updated_at)}</span>
            <StatusBadge status={a.status} />
            <ArrowRight className="size-4 text-faint transition group-hover:translate-x-0.5 group-hover:text-teal" />
          </Link>
        ))}
      </div>
    </section>
  );
}
