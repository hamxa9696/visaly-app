import { Link } from "react-router-dom";

/** The editor for an application's CV or letter; other files open as they are. */
export function editorFor(appId: string, file: string): string | null {
  const kind = file === "cv.pdf" ? "cv" : file === "letter.pdf" ? "letter" : null;
  return kind ? `/applications/${appId}/edit?doc=${kind}` : null;
}

/** A link to one of an application's files: the CV and letter open in the editor. */
export function DocLink({ appId, file, className, children }: {
  appId: string; file: string; className?: string; children: React.ReactNode;
}) {
  const to = editorFor(appId, file);
  return to
    ? <Link to={to} className={className}>{children}</Link>
    : <a href={`/api/files/${appId}/${file}`} target="_blank" rel="noreferrer" className={className}>{children}</a>;
}
