import { X } from "lucide-react";
import { ago, api, useApi, type Task } from "../api";
import { Empty, PageHeader, Spinner } from "../components/ui";
import { taskLabel } from "./Today";

function summary(t: Task) {
  const r = t.result;
  if (!r) return null;
  if (t.kind === "search") return Object.entries(r).map(([k, v]: [string, any]) => v.error ? `${k}: ${v.error}` : `${k}: ${v.found} found, ${v.new} new`).join(" · ");
  if (t.kind === "careers") return `${r.found} postings found, ${r.new} new`;
  if (t.kind === "prepare") return "Job ad read; application prepared";
  if (t.kind === "write" || t.kind === "write_ahead") return r.seconds ? `Written in ${Math.round(r.seconds / 60) || 1} min` : "Written";
  if (t.kind === "handover") return r.filled != null ? `${r.filled} answers filled${r.left?.length ? `, ${r.left.length} left for you` : ""}` : "Opened";
  if (t.kind === "submit") return r.state === "blocked" ? "Stopped before sending: it needs you" : r.state === "submitted" ? "Sent" : "Done";
  return null;
}

/** What went wrong, in words the candidate can act on; the technical text stays in the log. */
export function plainError(error: string | null | undefined) {
  const e = String(error || "");
  if (/CV_FIRST_LOOK: \d+ relevant, approved/i.test(e)) return "Your record has too few achievements that match this job to write an honest CV for it. Add more on What Visaly knows. Nothing was sent.";
  if (/figures not in the candidate's facts/i.test(e)) return "The letter mentioned numbers that aren't in your record, so it was not used. Nothing was sent.";
  if (/failed the checks/i.test(e)) return "The CV or letter didn't pass Visaly's checks, so nothing was sent.";
  if (/usage limit|rate limit/i.test(e)) return "The writer's plan limit was reached. It is tried again later.";
  if (/not logged in|sign.?in/i.test(e)) return "The writer isn't signed in. Sign in to Claude or Codex once, then try again.";
  if (/timed out|interrupted/i.test(e)) return "It took too long or was interrupted. It is tried again later.";
  return e.length > 140 ? e.slice(0, 140) + "…" : e || "It didn't finish.";
}

export default function Activity() {
  const { data, loading, reload } = useApi<Task[]>("/tasks", 2500);
  return (
    <div>
      <PageHeader title="Activity" sub="Everything Visaly has done and is doing on your computer, newest first. Writing runs one task at a time." />
      {loading && !data ? <div className="grid h-64 place-items-center"><Spinner /></div> :
        !data?.length ? <Empty title="Nothing has run yet">Searches, ad reading and writing will show up here.</Empty> : (
          <div className="card divide-y divide-line overflow-hidden">
            {data.map((t) => (
              <div key={t.id} className="flex items-center gap-4 px-5 py-3.5">
                <div className="grid size-8 place-items-center">
                  {t.status === "running" ? <Spinner /> : <span className={`size-2.5 rounded-full ${t.status === "done" ? "bg-emerald-400" : t.status === "failed" ? "bg-rose-400" : t.status === "cancelled" ? "bg-slate-300" : "bg-sky-300"}`} />}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-semibold">{taskLabel(t)}</div>
                  <div title={t.status === "failed" ? t.error ?? "" : undefined} className={`truncate text-xs ${t.status === "failed" ? "text-rose-600" : "text-muted"}`}>
                    {t.status === "running" ? t.progress : t.status === "failed" ? plainError(t.error) : t.status === "queued" ? "Waiting its turn" : summary(t) || (t.status === "done" ? "Done" : t.status === "cancelled" ? "Cancelled" : t.status)}
                  </div>
                </div>
                <span className="text-[11px] text-faint">{ago(t.finished_at || t.created_at)}</span>
                {(t.status === "queued" || t.status === "running") && <button onClick={() => api(`/tasks/${t.id}/cancel`, {}).then(reload)} className="btn btn-quiet size-8 px-0" title="Cancel"><X className="size-4" /></button>}
              </div>
            ))}
          </div>
        )}
    </div>
  );
}
