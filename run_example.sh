#!/usr/bin/env bash
# Launch the bundled demo PDF and timestamped narration script.
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
    echo "Dependencies are not installed yet. Run ./setup.sh first." >&2
    exit 1
fi

exec .venv/bin/python pdf_narrator.py \
    examples/example_document.pdf \
    examples/example_script.txt
