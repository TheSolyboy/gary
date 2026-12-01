#!/bin/bash
# Rebuild apps/ios/Gary/Resources/memory-stage.html (the desktop's 3D memory Stage for the
# iPhone's WKWebView). Needs node 24 and apps/desktop/node_modules (npm ci there).
set -euo pipefail
cd "$(dirname "$0")/../../.."
if [ -s "$HOME/.nvm/nvm.sh" ] && ! node --version 2>/dev/null | grep -q '^v2[4-9]'; then
  # shellcheck disable=SC1091
  source "$HOME/.nvm/nvm.sh" && nvm use 24 >/dev/null
fi
exec python3 apps/ios/scripts/memory_stage.py "$@"
