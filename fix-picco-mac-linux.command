#!/bin/bash
# Double-click this file (Mac) or run it in a terminal (Mac or Linux) to fix a BOOX Picco.
# See README.md.
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
  echo "This fix needs a small free tool called uv (https://docs.astral.sh/uv/)."
  read -r -p "Install it now? Type y and press Enter: " answer
  if [ "$answer" != "y" ] && [ "$answer" != "Y" ]; then
    echo "OK, not installing. See README.md for other ways to run the fix."
    exit 1
  fi
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

uv run fix_picco.py "$@"
echo
read -r -p "Press Enter to close this window."
