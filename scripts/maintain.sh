#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

MODE="commit"
for arg in "$@"; do
  case "$arg" in
    --release) MODE="release" ;;
    --deps) MODE="deps" ;;
    --audit) MODE="audit" ;;
    *) echo "usage: $0 [--release|--deps|--audit]" >&2; exit 2 ;;
  esac
done
if [ "${GATE_RELEASE:-0}" = "1" ]; then
  MODE="release"
fi

run_fix_aware_audit() {
  if [ -x "$HOME/.claude/bin/audit-lockfile.py" ]; then
    "$HOME/.claude/bin/audit-lockfile.py" uv --cwd .
    return
  fi
  python3 - <<'PY'
import json, subprocess, sys
proc = subprocess.run(["uv", "audit", "--locked", "--output-format", "json"], capture_output=True, text=True)
if proc.returncode not in (0, 1):
    sys.stderr.write(proc.stderr or proc.stdout)
    sys.exit(2)
data = json.loads(proc.stdout)
vulns = data.get("vulnerabilities", [])
adverse = data.get("adverse_statuses", [])
fixable = [v for v in vulns if v.get("fix_versions")]
for v in vulns:
    dep = v.get("dependency", {})
    fixes = v.get("fix_versions") or []
    tag = "BLOCK" if fixes else "REPORT"
    print(f"[{tag}] {dep.get('name')} {dep.get('version')} - {v.get('display_id') or v.get('id')} ({'fixed in ' + ', '.join(fixes) if fixes else 'no fix available'})")
for item in adverse:
    print(f"[BLOCK] adverse status: {item}")
if fixable or adverse:
    sys.exit(1)
PY
}

if [ "$MODE" = "audit" ]; then
  run_fix_aware_audit
  exit 0
fi

if [ "$MODE" = "deps" ]; then
  uvx uv-outdated
  run_fix_aware_audit
  exit 0
fi

uv run --frozen --extra dev ruff check scripts tests
uv run --frozen --extra dev ruff format --check scripts tests
uv run --frozen --extra dev pyright
uv run --frozen --extra dev python scripts/sync_release_surfaces.py --check
if command -v claude >/dev/null 2>&1; then
  claude plugin validate .
fi
PYTHONDONTWRITEBYTECODE=1 uv run --frozen --extra dev pytest -v --durations=10

lock_changed=0
if ! git diff --quiet HEAD -- uv.lock pyproject.toml 2>/dev/null; then
  lock_changed=1
fi
if [ "$MODE" = "release" ] || [ "$lock_changed" -eq 1 ]; then
  run_fix_aware_audit
fi
