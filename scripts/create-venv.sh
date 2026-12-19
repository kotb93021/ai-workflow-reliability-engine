#!/usr/bin/env bash
# Create a local virtual environment without changing global Python packages.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -x .venv/bin/python3 ]]; then
  if python3 -m venv .venv 2>/dev/null; then
    echo "Created .venv with ensurepip."
  else
    echo "python3 -m venv failed; creating .venv without pip."
    rm -rf .venv
    python3 -m venv --without-pip .venv
    PY_TAG="$(.venv/bin/python3 -c 'import sys; print(f"python{sys.version_info.major}.{sys.version_info.minor}")')"
    python3 -m pip install --target ".venv/lib/${PY_TAG}/site-packages" pip setuptools wheel
  fi
fi

.venv/bin/python3 -m pip install -e ".[dev]"
echo "Local environment ready: ${ROOT}/.venv"
