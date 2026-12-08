#!/usr/bin/env bash
# Render dashboard/index.html to PNG and PDF (one page) with headless Chrome / Chromium.
# Finds Chrome on Windows (Git Bash), macOS and Linux; override with CHROME=/path/to/chrome.
# Skips (exit 0) when no browser is found: the HTML dashboard is still built.
set -euo pipefail
cd "$(dirname "$0")/.."

CHROME="${CHROME:-}"
if [ -z "$CHROME" ]; then
  for c in "/c/Program Files/Google/Chrome/Application/chrome.exe" \
           "/c/Program Files (x86)/Google/Chrome/Application/chrome.exe" \
           "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
           "$(command -v google-chrome 2>/dev/null || true)" \
           "$(command -v chromium 2>/dev/null || true)" \
           "$(command -v chromium-browser 2>/dev/null || true)"; do
    if [ -n "$c" ] && [ -x "$c" ]; then CHROME="$c"; break; fi
  done
fi
if [ -z "$CHROME" ] || [ ! -x "$CHROME" ]; then
  echo "SKIPPED: Chrome/Chromium not found (set CHROME=...). dashboard/index.html is still up to date."
  exit 0
fi

# Chrome on Windows needs Windows paths; elsewhere plain paths work.
if command -v cygpath >/dev/null 2>&1; then
  winpath() { cygpath -w "$1"; }
  URL="file:///$(cygpath -m "$PWD/dashboard/index.html")"
else
  winpath() { echo "$1"; }
  URL="file://$PWD/dashboard/index.html"
fi

"$CHROME" --headless=new --disable-gpu --hide-scrollbars --window-size=1300,1700 \
  --screenshot="$(winpath "$PWD/dashboard/dashboard.png")" "$URL" 2>/dev/null
"$CHROME" --headless=new --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$(winpath "$PWD/dashboard/dashboard.pdf")" "$URL" 2>/dev/null
ls -la dashboard
if command -v pdfinfo >/dev/null 2>&1; then pdfinfo dashboard/dashboard.pdf | grep -E "^Pages"; fi
