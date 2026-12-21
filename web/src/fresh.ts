/**
 * The page reloads itself when the Mac's server has a newer build of the app than the one this
 * page loaded. Without this, a page left open keeps its old screens while the server already
 * sends new kinds of buttons, which the old page draws blank.
 */
const mine = () => document.querySelector('script[type="module"][src*="/assets/index-"]')?.getAttribute("src")?.split("/").pop();

/** True while the candidate has typed something that a reload would throw away. */
function typing() {
  const el = document.activeElement as HTMLInputElement | null;
  if (el && el.tagName === "INPUT" && el.value) return true;
  return [...document.querySelectorAll("textarea")].some((t) => t.value.trim());
}

export function keepFresh(build?: string | null) {
  const loaded = mine();
  if (!build || !loaded || build === loaded) return;
  if (sessionStorage.getItem("visaly-reloaded-for") === build) return; // tried once already: never loop
  const go = () => {
    if (typing()) return;
    sessionStorage.setItem("visaly-reloaded-for", build);
    window.location.reload();
  };
  go();
  const timer = setInterval(go, 3000);
  return () => clearInterval(timer);
}
