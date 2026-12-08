#!/usr/bin/env bash
# Render dashboard/index.html to PNG and PDF with headless Chrome (Windows path; override CHROME).
set -euo pipefail
cd "$(dirname "$0")/.."
CHROME="${CHROME:-/c/Program Files/Google/Chrome/Application/chrome.exe}"
URL="file:///$(cygpath -m "$PWD/dashboard/index.html")"
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --window-size=1300,1640 \
  --screenshot="$(cygpath -w "$PWD/dashboard/dashboard.png")" "$URL" 2>/dev/null
"$CHROME" --headless=new --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$(cygpath -w "$PWD/dashboard/dashboard.pdf")" "$URL" 2>/dev/null
ls -la dashboard
