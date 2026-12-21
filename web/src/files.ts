// Documents the candidate gives Visaly: single files, or whole folders (chosen or dropped),
// read one by one with the folder they came from, so Visaly knows "Certificates/…" is a
// certificate.
import { api } from "./api";

export const READABLE = [".pdf", ".docx", ".txt", ".md"];
export type Picked = { file: File; folder: string };
export type Sent = { added: string[]; same: string[]; skipped: string[]; failed: string[]; warnings: string[] };

const readable = (name: string) => READABLE.some((s) => name.toLowerCase().endsWith(s));
const hidden = (name: string) => name.startsWith(".") || name.startsWith("~$") || name === "Thumbs.db";

function dataUrl(file: File): Promise<string> {
  return new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = no; r.readAsDataURL(file); });
}

/** Files from a file input: with "Choose a folder", each knows its place in the folder. */
export function fromInput(list: FileList | null): Picked[] {
  return Array.from(list ?? []).map((file) => {
    const path = (file as File & { webkitRelativePath?: string }).webkitRelativePath || "";
    return { file, folder: path.split("/").slice(0, -1).join("/") };
  });
}

type Entry = { isFile: boolean; isDirectory: boolean; name: string; fullPath: string;
  file?: (ok: (f: File) => void, no: (e: unknown) => void) => void;
  createReader?: () => { readEntries: (ok: (e: Entry[]) => void, no: (e: unknown) => void) => void } };

async function walk(entry: Entry, out: Picked[]) {
  if (entry.isFile && entry.file) {
    const file = await new Promise<File>((ok, no) => entry.file!(ok, no));
    out.push({ file, folder: entry.fullPath.replace(/^\//, "").split("/").slice(0, -1).join("/") });
  } else if (entry.isDirectory && entry.createReader) {
    const reader = entry.createReader();
    for (;;) {  // a folder gives its entries in batches
      const batch = await new Promise<Entry[]>((ok, no) => reader.readEntries(ok, no));
      if (!batch.length) break;
      for (const child of batch) await walk(child, out);
    }
  }
}

/** Files dropped on the page, folders included (read through every subfolder). */
export async function fromDrop(data: DataTransfer): Promise<Picked[]> {
  const entries = Array.from(data.items ?? [])
    .map((item) => (item as DataTransferItem & { webkitGetAsEntry?: () => Entry | null }).webkitGetAsEntry?.())
    .filter(Boolean) as Entry[];
  if (!entries.length) return fromInput(data.files);
  const out: Picked[] = [];
  for (const entry of entries) await walk(entry, out);
  return out;
}

/** Send each readable file to Visaly; say what was added, already there, or left out. */
export async function send(picked: Picked[], status: (text: string) => void): Promise<Sent> {
  const sent: Sent = { added: [], same: [], skipped: [], failed: [], warnings: [] };
  const usable = picked.filter((p) => !hidden(p.file.name));
  for (const [i, { file, folder }] of usable.entries()) {
    if (!readable(file.name)) { sent.skipped.push(file.name); continue; }
    status(`Reading ${file.name} (${i + 1} of ${usable.length})…`);
    try {
      const r = await api<{ name: string; warning?: string; same?: boolean }>("/documents", { name: file.name, folder, data: await dataUrl(file) });
      if (r.same) sent.same.push(file.name);
      else sent.added.push(r.name);
      if (r.warning) sent.warnings.push(`${file.name}: ${r.warning}`);
    } catch (e) { sent.failed.push(`${file.name}: ${(e as Error).message}`); }
  }
  status("");
  return sent;
}

/** One line for the candidate about a batch. */
export function summary(s: Sent): string {
  const parts = [`${s.added.length} ${s.added.length === 1 ? "document" : "documents"} added`];
  if (s.same.length) parts.push(`${s.same.length} already here`);
  if (s.skipped.length) parts.push(`${s.skipped.length} left out (Visaly reads PDF, Word, text and Markdown; save images of certificates as PDF)`);
  if (s.failed.length) parts.push(`${s.failed.length} could not be read`);
  return parts.join(", ") + ".";
}
