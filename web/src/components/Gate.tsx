import type { ReactNode } from "react";
import { useApi } from "../api";
import Setup, { type SetupStatus } from "../pages/Setup";
import { Spinner } from "./ui";

/** Shows first-run setup until the candidate has finished it; then the app itself. */
export default function Gate({ children }: { children: ReactNode }) {
  const { data, error, reload } = useApi<SetupStatus>("/setup");
  if (error && !data) return <div className="grid h-screen place-items-center p-6 text-sm text-muted">Visaly could not start: {error}</div>;
  if (!data) return <div className="grid h-screen place-items-center"><Spinner /></div>;
  if (!data.done && !data.skipped) return <Setup status={data} reload={reload} />;
  return <>{children}</>;
}
