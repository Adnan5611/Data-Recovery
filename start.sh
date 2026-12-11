#!/usr/bin/env bash
# One-click launcher (Linux / macOS): creates a virtual env, installs
# dependencies and starts the GUI.
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Python 3 not found. Install Python 3.10+ first."
    exit 1
fi

if [ ! -d .venv ]; then
    echo "Creating virtual environment ..."
    python3 -m venv .venv
fi
# shellcheck disable=SC1091
. .venv/bin/activate

python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

exec python run.py
