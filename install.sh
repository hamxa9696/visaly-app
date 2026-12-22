#!/usr/bin/env bash
set -euo pipefail

# ./install.sh [--no-start]: installs Visaly, the Rolecraft skill and the `ja` engine, then
# starts Visaly and opens it in the browser (--no-start, JA_NO_START=1 or CI: only install).
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
codex_dir="${CODEX_HOME:-$HOME/.codex}"
claude_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
bin_dir="${JA_BIN_DIR:-$HOME/.local/bin}"
port="${VISALY_PORT:-8765}"
start=1
for arg in "$@"; do
  case "$arg" in
    --no-start) start=0 ;;
    *) printf 'Unknown option: %s (only --no-start)\n' "$arg" >&2; exit 2 ;;
  esac
done
if [[ -n "${JA_NO_START:-}" || -n "${CI:-}" ]]; then start=0; fi

# A copy downloaded as a ZIP is not a git copy, so Visaly's update button would never find a
# newer version: make it one (the public repository's main branch, tracked). Offline or without
# git it installs as it is and tries again next time.
repo_url="${VISALY_REPO:-https://github.com/hamxa9696/visaly-app.git}"
if [[ ! -e "$root/.git" ]] && command -v git >/dev/null 2>&1; then
  printf 'This copy was downloaded without git: connecting it to %s so it can update itself...\n' "$repo_url"
  before="$(cksum < "$root/install.sh")"
  if git -C "$root" init -q && git -C "$root" remote add origin "$repo_url" \
      && GIT_TERMINAL_PROMPT=0 git -C "$root" fetch -q --depth 1 origin main \
      && git -C "$root" checkout -q -f -B main --track origin/main; then
    printf 'Connected: Visaly can now update itself (an "Update now" button appears when a newer version is out).\n'
    if [[ "$(cksum < "$root/install.sh")" != "$before" ]]; then
      exec bash "$root/install.sh" "$@"  # the download was older: run the newer installer
    fi
  else
    rm -rf "$root/.git"
    printf 'Could not reach %s (offline?): installing this copy as it is. Run ./install.sh again later to connect it.\n' "$repo_url"
  fi
fi
case "$root" in
  */Downloads/*|*/Desktop/*)
    printf 'Note: Visaly is installed in %s. Keep this folder where it is (moving or deleting it stops Visaly),\n  or move it to %s/Visaly first and run ./install.sh there.\n' "$root" "$HOME" ;;
esac

# room on the disk first: Python packages and the form browser take about 2 GB while installing;
# a full disk stopped the install halfway with an error nobody could read
need_mb="${JA_MIN_FREE_MB:-2048}"
free_mb="$(df -Pk "$root" | awk 'NR==2 {print int($4 / 1024)}')"
if [[ -n "$free_mb" && "$free_mb" -lt "$need_mb" ]]; then
  printf 'Only %s MB is free on this disk; Visaly needs about %s MB to install.\n' "$free_mb" "$need_mb" >&2
  printf 'Free some space (empty the Bin, move large downloads elsewhere), then run ./install.sh again.\n' >&2
  exit 2
fi

# Python 3.11 or newer: JA_PYTHON, else the newest one found (a Mac's own python3 is often 3.9)
fits() { "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; }
find_python() {
  local candidate
  for candidate in python3.14 python3.13 python3.12 python3.11 python3 \
      /opt/homebrew/bin/python3 /usr/local/bin/python3 \
      /Library/Frameworks/Python.framework/Versions/3.1[1-9]/bin/python3; do
    if command -v "$candidate" >/dev/null 2>&1 && fits "$candidate"; then
      command -v "$candidate"; return 0
    fi
  done
  return 1
}
if [[ -n "${JA_PYTHON:-}" ]]; then
  python_bin="$JA_PYTHON"
  fits "$python_bin" || { printf 'JA_PYTHON (%s) is not Python 3.11 or later.\n' "$python_bin" >&2; exit 2; }
elif ! python_bin="$(find_python)"; then
  if [[ "$(uname -s)" == Darwin ]] && command -v brew >/dev/null 2>&1; then
    printf 'Python 3.11 or later is missing: installing Python 3.12 with Homebrew...\n'
    brew install python@3.12
    python_bin="$(find_python)" || { printf 'Python was installed but not found; open a new terminal and run ./install.sh again.\n' >&2; exit 2; }
  else
    printf 'Visaly needs Python 3.11 or later, and none was found.\n' >&2
    if [[ "$(uname -s)" == Darwin ]]; then
      printf '  Install it from https://www.python.org/downloads/ (the macOS installer), then run ./install.sh again.\n' >&2
    else
      printf '  Install it with your package manager, e.g.: sudo apt install python3.12 python3.12-venv\n' >&2
    fi
    exit 2
  fi
fi
printf 'Using %s (%s)\n' "$python_bin" "$("$python_bin" -c 'import platform; print(platform.python_version())')"

targets=()
if command -v codex >/dev/null 2>&1 || [[ -d "$codex_dir" ]]; then
  targets+=("$codex_dir/skills/rolecraft")
fi
if command -v codex >/dev/null 2>&1 || [[ -d "$HOME/.agents" ]]; then
  targets+=("$HOME/.agents/skills/rolecraft")
fi
if command -v claude >/dev/null 2>&1 || [[ -d "$claude_dir" ]]; then
  targets+=("$claude_dir/skills/rolecraft")
fi
for path in "$bin_dir/ja" "$bin_dir/visaly" ${targets[@]+"${targets[@]}"}; do
  expected="$root/skill"
  if [[ "$path" == "$bin_dir/ja" ]]; then expected="$root/.venv/bin/ja"; fi
  if [[ "$path" == "$bin_dir/visaly" ]]; then expected="$root/.venv/bin/visaly"; fi
  if [[ -e "$path" || -L "$path" ]]; then
    if [[ ! -L "$path" || "$(readlink "$path")" != "$expected" ]]; then
      other="$(readlink "$path" 2>/dev/null || true)"
      if [[ "$other" == */.venv/bin/* || "$other" == */skill ]]; then
        other="${other%/.venv/bin/*}"; other="${other%/skill}"
        printf 'Visaly is already installed in %s.\nUpdate and start that copy instead of installing a second one:\n  cd "%s" && git pull && ./install.sh\n' "$other" "$other" >&2
      else
        printf 'Existing path needs to be moved before installation: %s\n' "$path" >&2
      fi
      exit 2
    fi
  fi
done

venv="$root/.venv"
if [[ -e "$venv" || -L "$venv" ]]; then
  if [[ -L "$venv" || ! -f "$venv/.rolecraft-managed" ]]; then
    printf 'Existing virtual environment is outside this installer’s ownership: %s\n' "$venv" >&2
    exit 2
  fi
fi
"$python_bin" -m venv "$venv"
touch "$venv/.rolecraft-managed"
"$venv/bin/python" -m pip install --quiet --upgrade pip
# the engine and the `ja` command, PDF printing, and the Visaly app
"$venv/bin/python" -m pip install -e "$root[render,web]"
if [[ -n "${JA_CHROMIUM:-}" ]]; then
  JA_CHROMIUM="$(command -v "$JA_CHROMIUM")"
  export JA_CHROMIUM
fi
# Visaly's own form window needs Playwright's Chromium (Google Chrome no longer loads a helper
# from a folder), so it is installed even when JA_CHROMIUM names another browser for PDFs.
"$venv/bin/python" -m playwright install chromium
"$venv/bin/ja" doctor --render
if [[ -n "${JA_CHROMIUM:-}" ]]; then
  printf '%s\n' "$JA_CHROMIUM" > "$venv/rolecraft-chromium"
fi
(
  umask 077
  mkdir -p "${JA_DATA_HOME:-$HOME/job-apply-data}/candidates"
)
mkdir -p "$bin_dir"
if [[ ! -L "$bin_dir/ja" ]]; then ln -s "$root/.venv/bin/ja" "$bin_dir/ja"; fi
if [[ ! -L "$bin_dir/visaly" ]]; then ln -s "$root/.venv/bin/visaly" "$bin_dir/visaly"; fi
for path in ${targets[@]+"${targets[@]}"}; do
  mkdir -p "$(dirname -- "$path")"
  if [[ ! -L "$path" ]]; then ln -s "$root/skill" "$path"; fi
done
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) printf 'Add %s to PATH to run ja and visaly by name (or use the full path below).\n' "$bin_dir" ;;
esac
printf '\n'
# the writer: Claude Code or Codex on the candidate's own plan (installed and signed in once)
writers=0
"$venv/bin/python" -m ja.writer_check || writers=$?
if [[ "$writers" == 3 && -t 0 && -z "${CI:-}" ]]; then
  read -r -p 'Install Claude Code now with the official installer from claude.ai? [y/N] ' answer
  if [[ "$answer" =~ ^([yY]|yes)$ ]]; then
    curl -fsSL https://claude.ai/install.sh | bash
    printf 'Claude Code is installed. Open a new terminal, run: claude   then type /login to sign in.\n'
  else
    printf "Skipped. Visaly's Writer step shows how to install Codex or Claude when you are ready.\n"
  fi
fi
printf '\nRolecraft and Visaly are installed.\n'
printf '  Start Visaly next time:   %s/visaly   (opens http://127.0.0.1:%s in your browser)\n' "$bin_dir" "$port"
if [[ "$start" == 1 ]]; then
  # started in the background, so it keeps running after this installer (and an agent's
  # shell) ends; its log is in the data folder
  log="${JA_DATA_HOME:-$HOME/job-apply-data}/visaly.log"
  PYTHONUNBUFFERED=1 nohup "$venv/bin/visaly" > "$log" 2>&1 < /dev/null &
  # the address it says it uses: another program on the usual port moves it to the next one
  url="http://127.0.0.1:$port"
  for _ in $(seq 1 60); do
    said="$(grep -oE 'http://127\.0\.0\.1:[0-9]+' "$log" 2>/dev/null | head -1 || true)"
    if [[ -n "$said" ]]; then url="$said"; fi
    if curl -fsS -o /dev/null "$url/api/setup" 2>/dev/null; then break; fi
    sleep 1
  done
  if curl -fsS -o /dev/null "$url/api/setup" 2>/dev/null; then
    printf '\nVisaly is running: %s (opened in your browser). Set-up starts there.\n' "$url"
  else
    printf '\nVisaly did not start; its log: %s\n' "$log" >&2
    exit 4
  fi
fi
