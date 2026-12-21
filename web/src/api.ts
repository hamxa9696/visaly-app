import { useCallback, useEffect, useRef, useState } from "react";

export async function api<T = any>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, body === undefined ? {} : {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data as T;
}

/** Fetch a path, optionally re-fetching every `every` ms. */
export function useApi<T = any>(path: string | null, every = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const live = useRef(true);
  const load = useCallback(async () => {
    if (!path) return;
    try { const d = await api<T>(path); if (live.current) { setData(d); setError(null); } }
    catch (e) { if (live.current) setError((e as Error).message); }
    finally { if (live.current) setLoading(false); }
  }, [path]);
  useEffect(() => {
    live.current = true; setLoading(true); load();
    const t = every ? setInterval(load, every) : undefined;
    return () => { live.current = false; if (t) clearInterval(t); };
  }, [load, every]);
  return { data, error, loading, reload: load, setData };
}

export type Job = {
  id: string; title: string; company: string; location: string; country?: string; remote: boolean;
  tier: number; tier_label: string; sponsorship: string; source: string; board: string;
  family: string | null; first_seen: string; saved: string | null; url: string;
  country_name: string; route_kind: "programme" | "register" | "ad" | "none";
  category: "sales" | "delivery" | "customer_success" | "coordination" | null;
  collar: "white" | "blue" | null;
  posted_at?: string | null; closes_at?: string | null; last_seen?: string | null;
  chance?: number; size?: "small" | "medium" | "large"; restriction?: string | null;
};
export type Task = {
  id: string; kind: string; ref: string | null; status: string; progress: string | null;
  error: string | null; result: any; created_at: string; finished_at: string | null; payload: any;
};

export function ago(iso?: string | null) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
