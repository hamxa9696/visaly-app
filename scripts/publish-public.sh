#!/usr/bin/env bash
# Publishes this repository's code to the public repository that people install Visaly from,
# as one new commit with a neutral author: the public copy carries no history of this one.
#
#   scripts/publish-public.sh [branch]        (default: main)
#
# VISALY_PUBLIC_REPO   the public repository (default https://github.com/hamxa9696/visaly-app.git)
# VISALY_PUBLISH_BLOCK words that must never be published, e.g. your own name and phone number,
#                      as one pattern: "First Last|0300 1234567" (checked case-insensitively)
set -euo pipefail

branch="${1:-main}"
public="${VISALY_PUBLIC_REPO:-https://github.com/hamxa9696/visaly-app.git}"
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
sha="$(git -C "$root" rev-parse --short "$branch")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

git clone -q "$public" "$work/public" 2>/dev/null || { git init -q "$work/public"; git -C "$work/public" remote add origin "$public"; }
git -C "$work/public" checkout -q -B main
find "$work/public" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
git -C "$root" archive "$branch" | tar -x -C "$work/public"

# never candidate data, keys or the words named in VISALY_PUBLISH_BLOCK
found="$(cd "$work/public" && find . -path ./.git -prune -o -type f \( -name '*.db' -o -name '*.sqlite' \
  -o -name '.env' -o -name '.env.*' -o -name '*.pem' -o -path '*job-apply-data*' \) -print)"
if [[ -n "$found" ]]; then printf 'Not published: these files must stay private:\n%s\n' "$found" >&2; exit 2; fi
if grep -rIlE '(sk-ant-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY)' \
    --exclude-dir=.git "$work/public" >/dev/null; then
  printf 'Not published: a key or token is in the code.\n' >&2; exit 2
fi
if [[ -n "${VISALY_PUBLISH_BLOCK:-}" ]] && grep -rIilE "$VISALY_PUBLISH_BLOCK" --exclude-dir=.git "$work/public"; then
  printf 'Not published: the files above contain words from VISALY_PUBLISH_BLOCK.\n' >&2; exit 2
fi

cd "$work/public"
git add -A
if git diff --cached --quiet; then printf 'The public repository already has %s.\n' "$sha"; exit 0; fi
GIT_AUTHOR_NAME=Visaly GIT_AUTHOR_EMAIL=visaly@users.noreply.github.com \
GIT_COMMITTER_NAME=Visaly GIT_COMMITTER_EMAIL=visaly@users.noreply.github.com \
  git commit -q -m "Visaly ($sha)"
git push -q origin main
printf 'Published %s to %s\n' "$sha" "$public"
