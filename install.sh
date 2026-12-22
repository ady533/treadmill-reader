#!/usr/bin/env bash
# Treadmill reader - install or update on a Linux machine (no sudo, no pip: python3 is all it needs).
#
#   curl -fsSL https://raw.githubusercontent.com/ady533/treadmill-reader/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/ady533/treadmill-reader/main/install.sh | bash -s -- --audio
#
# Options:  --audio          also download the audiobooks (about 350 MB)
#           --dir DIR        install into DIR (default ~/treadmill)
#           --no-service     don't set up the systemd user service; start it yourself with: DIR/treadmill local
#           --no-tailscale   listen on 127.0.0.1 only, even when Tailscale is here
# Running it again updates the code and the two books and keeps your bookmarks, notes and any books you added.
set -euo pipefail

main() {
  local repo="${TREADMILL_REPO:-ady533/treadmill-reader}"
  local base="${TREADMILL_BASE:-https://codeload.github.com/$repo/tar.gz/refs/heads}"
  local dir="${TREADMILL_DIR:-$HOME/treadmill}" audio=0 service=1 tailnet=1

  while [ $# -gt 0 ]; do
    case "$1" in
      --audio) audio=1 ;;
      --dir) dir="${2:?--dir needs a folder}"; shift ;;
      --dir=*) dir="${1#--dir=}" ;;
      --no-service) service=0 ;;
      --no-tailscale) tailnet=0 ;;
      -h|--help) usage; return 0 ;;
      *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
  done

  # ---- what it needs
  command -v python3 >/dev/null || die "python3 is needed (e.g. sudo apt install python3)"
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || die "python3 3.8 or newer is needed"
  command -v curl >/dev/null || die "curl is needed"
  command -v tar >/dev/null || die "tar is needed"
  [ "$(uname -s)" = Linux ] || say "note: made for Linux; on $(uname -s) start it with $dir/treadmill local"

  # ---- never write over something that is not ours
  if [ -e "$dir" ] && [ ! -f "$dir/.from-treadmill-reader" ]; then
    if [ -n "$(ls -A "$dir" 2>/dev/null)" ]; then
      die "$dir exists and is not a treadmill-reader install. Move it away, or use --dir SOMEWHERE-ELSE"
    fi
  fi
  local updating=0
  [ -f "$dir/.from-treadmill-reader" ] && updating=1

  # downloads go inside the install folder, not /tmp (often a small RAM disk on a rented server)
  mkdir -p "$dir"
  [ -f "$dir/.from-treadmill-reader" ] || echo "install started" > "$dir/.from-treadmill-reader"   # ours from now on
  TMP_DIR="$(mktemp -d "$dir/.download.XXXXXX")"
  trap 'rm -rf "${TMP_DIR:-}"' EXIT
  local tmp="$TMP_DIR"

  say "downloading the reader..."
  fetch "$base/main" "$tmp/main.tar.gz"
  mkdir "$tmp/main"
  tar -xzf "$tmp/main.tar.gz" -C "$tmp/main" --strip-components=1 --no-same-owner
  local src="$tmp/main"
  [ -f "$src/serve.py" ] && [ -f "$src/treadmill" ] || die "the download does not look like the reader"

  # ---- code, pages and the two books (your own books and bookmarks are never touched)
  mkdir -p "$dir/.treadmill" "$dir/books"
  ( cd "$src" && tar -cf - --exclude=./data --exclude=./books/library.json --exclude=./install.sh . ) \
    | tar -xf - -C "$dir" --no-same-owner
  cp "$src/install.sh" "$dir/install.sh"
  # the library: add the two books to yours (or start it with them)
  python3 -I - "$src/books/library.json" "$dir/books/library.json" <<'PY'
import json, os, sys
new, path = sys.argv[1], sys.argv[2]
with open(new, encoding="utf-8") as f:
    add = json.load(f)
lib = {}
if os.path.exists(path):
    with open(path, encoding="utf-8") as f:
        lib = json.load(f)
lib.update(add)
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(lib, f, indent=1)
    f.write("\n")
os.replace(tmp, path)
PY
  # name cards, maps and pictures, modern English, extra cards and the texts they open
  ( cd "$src/data" && tar -cf - . ) | tar -xf - -C "$dir/.treadmill" --no-same-owner

  if [ "$audio" = 1 ]; then
    say "downloading the audiobooks (about 350 MB)..."
    fetch "$base/audio" "$tmp/audio.tar.gz"
    mkdir -p "$tmp/audio" "$dir/.treadmill/audio"
    tar -xzf "$tmp/audio.tar.gz" -C "$tmp/audio" --strip-components=1 --no-same-owner
    [ -d "$tmp/audio/audio" ] || die "the audio download does not look right"
    ( cd "$tmp/audio/audio" && tar -cf - . ) | tar -xf - -C "$dir/.treadmill/audio" --no-same-owner
  fi
  date -u +"%Y-%m-%dT%H:%M:%SZ $(cat "$src/VERSION" 2>/dev/null)" > "$dir/.from-treadmill-reader"

  # ---- run it
  local port=8777 url="http://127.0.0.1:8777/"
  if [ "$service" = 1 ] && command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
    if [ "$updating" = 0 ] && port_busy "$port"; then
      say ""
      say "Something else already listens on port $port, so the reader was installed but not started."
      say "Stop that, then run:  $dir/treadmill service install"
    else
      local flags=()
      if [ "$tailnet" = 0 ] || ! command -v tailscale >/dev/null; then flags+=(--no-tailnet); fi
      python3 -I "$dir/treadmill" service install --restart ${flags[@]+"${flags[@]}"}
    fi
  else
    say ""
    say "Start it with:  $dir/treadmill local      (stop: $dir/treadmill off)"
  fi

  say ""
  say "Done. On this machine open  $url"
  if [ "$tailnet" = 1 ] && command -v tailscale >/dev/null && [ "$service" = 1 ]; then
    say "From your phone or laptop on your tailnet: the tailnet address printed above (port $port)."
  else
    say "From another computer:  ssh -L $port:127.0.0.1:$port YOU@THIS-SERVER   then open $url there."
  fi
  say "Keys: press ? on a reading or Listen page.  Add your own books:  $dir/treadmill add BOOK.epub"
  [ "$audio" = 1 ] || say "Audiobooks for the two books:  curl -fsSL https://raw.githubusercontent.com/$repo/main/install.sh | bash -s -- --audio"
}

usage() {
  cat <<'USAGE'
Treadmill reader installer.
  curl -fsSL https://raw.githubusercontent.com/ady533/treadmill-reader/main/install.sh | bash -s -- [options]
  --audio          also download the audiobooks (about 350 MB)
  --dir DIR        install into DIR (default ~/treadmill)
  --no-service     don't set up the systemd user service (start it with DIR/treadmill local)
  --no-tailscale   listen on 127.0.0.1 only, even when Tailscale is here
Run it again to update: your bookmarks, notes and own books are kept.
USAGE
}
say() { printf '%s\n' "$*"; }
die() { printf 'treadmill install: %s\n' "$*" >&2; exit 1; }
fetch() { curl -fL --proto '=https,file' --retry 3 --progress-bar -o "$2" "$1" || die "could not download $1"; }
port_busy() {
  if command -v ss >/dev/null; then ss -ltnH "( sport = :$1 )" 2>/dev/null | grep -q .;
  else (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; fi
}

main "$@"
