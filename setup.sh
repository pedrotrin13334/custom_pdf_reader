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

BIN_DIR="${PDF_NARRATOR_BIN_DIR:-$HOME/.local/bin}"
echo
if mkdir -p "$BIN_DIR" 2>/dev/null && [ -w "$BIN_DIR" ]; then
    ln -sfn "$PWD/pdf_reader" "$BIN_DIR/pdf_reader"
    echo "Installed command: $BIN_DIR/pdf_reader"
    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *) echo "Add $BIN_DIR to PATH to run 'pdf_reader' from anywhere." ;;
    esac
else
    echo "Could not install 'pdf_reader' in $BIN_DIR." >&2
    echo "You can still run ./pdf_reader from this folder." >&2
fi

COMPLETION_DIR="${PDF_NARRATOR_COMPLETION_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/bash-completion/completions}"
echo
if mkdir -p "$COMPLETION_DIR" 2>/dev/null && [ -w "$COMPLETION_DIR" ]; then
    ln -sfn "$PWD/completions/pdf_reader.bash" "$COMPLETION_DIR/pdf_reader"
    echo "Installed Bash completion: $COMPLETION_DIR/pdf_reader"
    echo "Start a new shell, or source that file, to enable Tab completion."
else
    echo "Could not install Bash completion in $COMPLETION_DIR." >&2
    echo "You can still source $PWD/completions/pdf_reader.bash manually." >&2
fi

echo
echo "Setup complete."
echo
echo "Launch the app:"
echo "  pdf_reader"
echo
echo "Open a matching PDF/script pair in the current folder:"
echo "  pdf_reader NAME ."
echo
echo "Create a narration with Claude Code:"
echo "  pdf_reader --create NAME"
echo
echo "Run the bundled demo:"
echo "  ./run_example.sh"
