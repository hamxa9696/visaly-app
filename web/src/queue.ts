import { useEffect, useRef } from "react";
import { useApi } from "./api";

export type QueueItem = { application_id: string; title: string; company: string; country?: string; url?: string };
export type Need = QueueItem & {
  type: "check" | "robot" | "signin" | "question" | "link" | "form" | "error" | "prep" | "email";
  title: string; steps: string[]; actions: ("open" | "own" | "files" | "sent" | "retry" | "review" | "answer" | "mail")[]; at: string | null;
  email?: { to: string; subject: string; body: string; include?: string } | null;
  questions?: string[];
  job_title?: string;
  form?: { id: string; name: string; shape: string; handling: string } | null;
  tab?: { state: "opening" | "ready" | "sent" | "closed" | "error" | "later"; filled: number; missing: string[]; note: string } | null;
};
export type Queue = {
  auto: boolean; paused: boolean; consent_text: string; consented_at: string | null;
  limit: number; sent_today: number;
  sending: (QueueItem & { progress: string | null; status: string; task_id: string })[];
  writing: { job_id: string; title: string; company: string; progress: string | null; status: string }[];
  up_next: QueueItem[]; to_write: QueueItem[]; needs_you: Need[]; retry_next_run: Need[]; recent: (QueueItem & { at: string })[];
};

/** The queue, refreshed every few seconds; a desktop alert fires when something new needs you. */
export function useQueue(every = 3000) {
  const q = useApi<Queue>("/queue", every);
  const seen = useRef<Set<string> | null>(null);
  useEffect(() => {
    const needs = q.data?.needs_you;
    if (!needs) return;
    const keys = needs.map((n) => `${n.application_id}:${n.type}`);
    if (seen.current) {
      const fresh = needs.filter((n, i) => !seen.current!.has(keys[i]));
      if (fresh.length && "Notification" in window && Notification.permission === "granted") {
        const n = fresh[0];
        const note = new Notification(`${n.company || "An application"} needs you`, {
          body: `${n.title}. ${n.steps[0] ?? ""}`, tag: keys[needs.indexOf(n)],
        });
        note.onclick = () => { window.focus(); location.assign("/jobs?tab=desk"); };
      }
    }
    seen.current = new Set(keys);
  }, [q.data]);
  return q;
}
