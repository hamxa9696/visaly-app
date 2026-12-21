import { Minus, Play, Plus } from "lucide-react";
import { useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import type { RunStatus } from "../run";
import { flag, useToast } from "./ui";

const NAMES: Record<string, string> = { CA: "Canada", FR: "France", IT: "Italy", GB: "United Kingdom", IE: "Ireland", NL: "Netherlands" };

/** The 'Start applying' dialog: countries in order, how many to send in each, consent once. */
export default function StartRun({ status, onClose }: { status: RunStatus; onClose: () => void }) {
  const [per, setPer] = useState(status.per_country_default || 10);
  const [program, setProgram] = useState(status.program_default ?? Math.floor((status.per_country_default || 10) / 2));
  const [perCompany, setPerCompany] = useState(status.per_company_default ?? 2);
  const pools = status.pools ?? {};
  const [anyRole, setAnyRole] = useState(status.any_role_default ?? true);
  const [off, setOff] = useState<string[]>([]);
  const [agreed, setAgreed] = useState(status.consented);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();
  const countries = status.countries_default.filter((c) => !off.includes(c));

  async function start() {
    setBusy(true);
    try {
      if (!status.consented) await api("/queue/auto", { on: true, consent: true });
      await api("/run/start", { per_country: per, countries, program: Math.min(program, per), per_company: perCompany, any_role: anyRole });
      onClose();
      navigate("/jobs?tab=desk");
    } catch (e) { toast((e as Error).message, "error"); setBusy(false); }
  }

  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-deep/35 p-4 backdrop-blur-md" onClick={onClose}>
      <div className="card my-auto w-full max-w-lg !bg-white/90 p-7" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-xl font-semibold tracking-[-0.01em]">Start applying</h2>
        <p className="mt-1 text-sm text-muted">Visaly works through your countries in this order. In each one it picks the best jobs, writes the CV and cover letter, and sends them until it reaches your number.</p>

        <ol className="mt-5 space-y-1">
          {status.countries_default.map((c, i) => {
            const on = !off.includes(c);
            return (
              <li key={c}>
                <label className={`flex cursor-pointer items-center gap-3 rounded-xl px-3.5 py-2 ring-1 ring-inset transition ${on ? "bg-white/80 ring-black/[.06]" : "bg-transparent text-faint ring-transparent"}`}>
                  <span className="w-4 text-right text-xs tabular-nums text-faint">{on ? countries.indexOf(c) + 1 : ""}</span>
                  <span aria-hidden>{flag(c)}</span>
                  <span className="flex-1 text-sm font-medium">{NAMES[c] ?? c}{i === 0 && on && <span className="ml-2 text-xs font-normal text-teal-700">First</span>}</span>
                  {pools[c] && <span className="text-xs tabular-nums text-muted">{anyRole ? pools[c].program_any ?? pools[c].program : pools[c].program} program · {anyRole ? pools[c].visa_any ?? pools[c].visa : pools[c].visa} visa</span>}
                  <input type="checkbox" checked={on} onChange={() => setOff((o) => on ? [...o, c] : o.filter((x) => x !== c))} className="size-4 accent-teal-600" />
                </label>
              </li>
            );
          })}
        </ol>

        <div className="mt-5 divide-y divide-teal-900/[.06] rounded-2xl bg-teal-50/60 px-4">
          <Stepper label="Applications per country" hint={`Suggested: 10. Up to ${per * countries.length} in this run, at most 30 a day.`} value={per} set={(v) => setPer(Math.max(1, Math.min(30, v)))} />
          <Stepper label="From immigration program employers" hint="Tried first. If a country has fewer, the rest come from employers that offer visas." value={Math.min(program, per)} set={(v) => setProgram(Math.max(0, Math.min(per, v)))} />
          <label className="flex cursor-pointer items-center justify-between gap-4 py-3">
            <div>
              <div className="text-sm font-medium">Include blue-collar jobs</div>
              <div className="text-xs text-muted">Hands-on jobs anyone can be trained for (warehouse, farm, food plant, store, cleaning) at employers with a visa route. Your own roles always go first; other professions such as engineering are never included.</div>
            </div>
            <input type="checkbox" className="size-4 accent-teal-600" checked={anyRole} onChange={(e) => setAnyRole(e.target.checked)} />
          </label>
          <Stepper label="At most per company" hint="So one employer can't fill the run." value={perCompany} set={(v) => setPerCompany(Math.max(1, Math.min(10, v)))} />
        </div>
        <p className="mt-2 px-1 text-xs text-muted">Program: employers taking part in an immigration program (for example the Atlantic Immigration Program). Visa: employers on an official sponsor list, or ads that offer sponsorship. Counts follow the switch above.</p>

        {!status.consented && (
          <label className="mt-4 flex cursor-pointer gap-3 rounded-2xl bg-white/70 p-4 text-sm leading-relaxed text-ink/80 ring-1 ring-inset ring-black/[.05]">
            <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} className="mt-1 size-4 shrink-0 accent-teal-600" />
            <span>{status.consent_text}</span>
          </label>
        )}

        <p className="mt-4 text-xs text-muted">Robot checks, sign-ins and questions your profile can't answer are never done for you. Those jobs are set aside with steps, and the run moves on.</p>
        <div className="mt-6 flex justify-end gap-2">
          <button className="btn btn-quiet" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={busy || !agreed || !countries.length} onClick={start}><Play className="size-4" />Start applying</button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

function Stepper({ label, hint, value, set }: { label: string; hint: string; value: number; set: (v: number) => void }) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <div>
        <div className="text-sm font-medium">{label}</div>
        <div className="text-xs text-muted">{hint}</div>
      </div>
      <div className="flex items-center gap-1">
        <button className="btn btn-ghost size-8 !p-0" aria-label={`Fewer: ${label}`} onClick={() => set(value - 1)}><Minus className="size-4" /></button>
        <span className="w-8 text-center text-lg font-semibold tabular-nums">{value}</span>
        <button className="btn btn-ghost size-8 !p-0" aria-label={`More: ${label}`} onClick={() => set(value + 1)}><Plus className="size-4" /></button>
      </div>
    </div>
  );
}
