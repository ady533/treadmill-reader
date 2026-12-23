#!/usr/bin/env bash
# Make the Python the artefact tools need, in its own folder (no sudo; nothing is installed system-wide):
#   bash ~/treadmill/artefacts/tools/setup.sh [--no-maps] [--no-browser]
# Creates <install>/artefacts-work/.venv with
#   playwright + its Chromium   to look at pictures and maps as PNGs (preview.py, mapshot.py, stills.py); the
#                               browser is downloaded into ~/.cache/ms-playwright (about 300 MB)
#   numpy + shapely             to draw base maps (basemap.py)    --no-maps leaves these out
# check.py, merge.py, names.py, cards.py, newbook.py, addmap.py and job.py need only python3 (no venv).
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
install_dir="${TREADMILL_DIR:-$(dirname "$(dirname "$here")")}"
work="${TREADMILL_ARTEFACTS_WORK:-$install_dir/artefacts-work}"
maps=1 browser=1
for a in "$@"; do
  case "$a" in
    --no-maps) maps=0 ;;
    --no-browser) browser=0 ;;
    *) echo "usage: setup.sh [--no-maps] [--no-browser]" >&2; exit 2 ;;
  esac
done
mkdir -p "$work"
if [ ! -x "$work/.venv/bin/python" ]; then
  python3 -m venv "$work/.venv" || { echo "python3 -m venv failed: on Debian/Ubuntu install python3-venv (sudo apt install python3-venv)" >&2; exit 1; }
fi
py="$work/.venv/bin/python"
"$py" -m pip install --quiet --upgrade pip
pkgs=(playwright)
[ "$maps" = 1 ] && pkgs+=(numpy shapely)
"$py" -m pip install --quiet "${pkgs[@]}"
if [ "$browser" = 1 ]; then
  "$py" -m playwright install chromium
fi
# a quick test: render a tiny picture
if [ "$browser" = 1 ]; then
  "$py" -I - <<'PY' || { echo; echo "Chromium could not start. It may need system libraries: run (with sudo)  $py -m playwright install-deps chromium"; exit 1; }
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(); pg.set_content("<svg width='10' height='10'></svg>"); b.close()
PY
fi
echo "ready: $py"
