import { BadgeCheck, Languages, MapPin } from "lucide-react";
import { Link } from "react-router-dom";
import { useApi } from "../api";
import { Empty, PageHeader, Spinner } from "../components/ui";
import FormAnswers from "../components/FormAnswers";

const LEVEL: Record<string, string> = { C2: "Native", C1: "Fluent", B2: "Professional", B1: "Intermediate", A2: "Basic", A1: "Beginner" };
const LANG: Record<string, string> = { en: "English", fr: "French", ja: "Japanese", ur: "Urdu", de: "German", nl: "Dutch", sv: "Swedish", es: "Spanish", ar: "Arabic" };

export default function Profile() {
  const { data } = useApi<any>("/profile");
  if (!data) return <div className="grid h-64 place-items-center"><Spinner /></div>;
  if (!data.confirmed) return <Empty title="No confirmed profile yet">Your profile is built from your CV and confirmed by you before anything is written.</Empty>;
  const positionings = Array.isArray(data.positionings) ? data.positionings : [];
  return (
    <div className="max-w-4xl">
      <PageHeader title="Profile" sub="Who you are and the answers Visaly gives on application forms. Nothing outside your confirmed facts is ever claimed." />
      <section className="card p-6">
        <div className="flex flex-wrap items-center gap-4">
          <div className="grid size-14 shrink-0 place-items-center rounded-2xl brand-gradient text-xl font-bold text-white">{data.name?.[0]}</div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 text-xl font-semibold">{data.name}<BadgeCheck className="size-5 text-teal" aria-label="Confirmed" /></div>
            <div className="mt-0.5 flex flex-wrap items-center gap-x-3 text-sm text-muted">
              {data.city && <span className="inline-flex items-center gap-1"><MapPin className="size-3.5" />{data.city}</span>}
              <span>Confirmed on {new Date(Number(data.confirmed_at) / 1e6).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" })}</span>
            </div>
          </div>
          <Link to="/documents?tab=knows" className="btn btn-ghost">See what Visaly knows</Link>
        </div>
        <div className="mt-5 border-t border-line pt-4">
          <h2 className="mb-2.5 flex items-center gap-2 text-sm font-semibold"><Languages className="size-4 text-teal" />Languages</h2>
          <ul className="flex flex-wrap gap-2">{Object.entries(data.languages ?? {}).map(([k, v]) => (
            <li key={k} className="rounded-xl bg-canvas px-3 py-1.5 text-sm ring-1 ring-inset ring-line">
              <span className="font-medium">{LANG[k] ?? k}</span> <span className="text-muted">{LEVEL[String(v)] ?? String(v)} ({String(v)})</span></li>
          ))}</ul>
        </div>
        {positionings.length > 0 && (
          <div className="mt-5 border-t border-line pt-4">
            <h2 className="mb-2.5 text-sm font-semibold">How you're positioned</h2>
            <ul className="flex flex-wrap gap-2">{positionings.map((p: any, i: number) => <li key={i} className="rounded-xl bg-canvas px-3 py-1.5 text-sm">{typeof p === "string" ? p : p.title ?? p.headline ?? p.family ?? ""}</li>)}</ul>
          </div>
        )}
      </section>
      <FormAnswers />
    </div>
  );
}
