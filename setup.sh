#!/usr/bin/env bash
# Create a local virtualenv and install the PDF Narrator's dependencies.
set -euo pipefail

cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"

if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "Python 3 was not found. Install Python 3.10 or newer first." >&2
    exit 1
fi

if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
    echo "Python 3.10 or newer is required; found $("$PYTHON" --version 2>&1)." >&2
    exit 1
fi

if ! "$PYTHON" -c 'import tkinter' >/dev/null 2>&1; then
    echo "Python tkinter is missing." >&2
    echo "On Ubuntu/Debian, install it with: sudo apt install python3-tk" >&2
    echo "On Fedora: sudo dnf install python3-tkinter" >&2
    exit 1
fi

if [ ! -d ".venv" ]; then
    echo "Creating .venv ..."
    "$PYTHON" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

echo
echo "Setup complete."
echo
echo "Launch the app:"
echo "  .venv/bin/python pdf_narrator.py"
echo
echo "Run the bundled demo:"
echo "  ./run_example.sh"
