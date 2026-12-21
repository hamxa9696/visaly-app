import { useApi } from "./api";

export type Stage = "picked" | "reading" | "writing" | "sending" | "sent" | "needs_you" | "skipped";
export type RunItem = { by?: string;
  vacancy_id: string; country: string; title: string; company: string; url: string; route: string;
  sendable: boolean; lane?: "program" | "visa"; job_id: string | null; app_id: string | null; stage: Stage; detail: string | null;
  at: string; progress: string | null; documents: { name: string; file: string }[];
};
export type Shortlisted = { id: string; title: string; company: string; collar: "white" | "blue"; category: string | null; lane: "program" | "visa"; route: string; sendable: boolean; chance?: number; size?: "small" | "medium" | "large" };
export type RunCountry = { country: string; name: string; sent: number; program_sent?: number; needs_you: number; tried: number; state: "done" | "now" | "next"; shortlist?: Shortlisted[] | null };
export type LogLine = { at: string; country: string | null; text: string; level: "info" | "warn" | "done" };
export type Run = {
  id: string; status: "running" | "waiting" | "stopped" | "done"; started_at: string; per_country: number; batch?: number | null;
  current: number; program?: number; per_company?: number; country: string | null; countries: RunCountry[]; items: RunItem[]; sent: number; log: LogLine[];
};
export type RunStatus = {
  consented: boolean; consent_text: string; per_country_default: number; program_default?: number; per_company_default?: number;
  pools?: Record<string, { visa: number; program: number; visa_any?: number; program_any?: number }>;
  any_role_default?: boolean; countries_default: string[]; run: Run | null;
};

export const useRun = (every = 2500) => useApi<RunStatus>("/run", every);
export const isLive = (r?: Run | null) => r?.status === "running" || r?.status === "waiting";
