#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PS1_PATH="$SCRIPT_DIR/smoke_check.ps1"
WINDOWS_POWERSHELL="/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"

if command -v pwsh >/dev/null 2>&1; then
  exec pwsh -ExecutionPolicy Bypass -File "$PS1_PATH"
fi

if [[ -x "$WINDOWS_POWERSHELL" ]]; then
  exec "$WINDOWS_POWERSHELL" -ExecutionPolicy Bypass -File "$PS1_PATH"
fi

echo "Unable to find PowerShell. Install PowerShell 7 ('pwsh') or use Windows PowerShell at:" >&2
echo "  $WINDOWS_POWERSHELL" >&2
exit 1
