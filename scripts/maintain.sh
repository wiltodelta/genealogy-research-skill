#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

uv run --extra dev ruff check scripts tests
uv run --extra dev pyright
PYTHONDONTWRITEBYTECODE=1 uv run --extra dev pytest -v
