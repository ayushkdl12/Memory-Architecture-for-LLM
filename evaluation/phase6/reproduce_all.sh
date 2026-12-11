#!/usr/bin/env bash
# Phase 6: Clean-checkout offline verification and test suite runner.
# For fresh Ollama inference runs, set DATABASE_URL to a dedicated memory_phase3b_* DB.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"

echo "=== 1. Git revision & status ==="
git rev-parse HEAD
git status --short

echo "=== 2. Offline benchmark & audit reconciliations ==="
python3 evaluation/phase3/compare_runs.py
python3 evaluation/phase3b/audit_fourarm_150.py
python3 evaluation/phase4/reconcile_locomo.py
python3 evaluation/phase4/verify_longmemeval.py

echo "=== 3. Phase 3B & Phase 5 unit tests (no DB/Ollama required) ==="
backend/.venv/bin/python -m pytest \
  evaluation/phase3b/test_phase3b.py \
  evaluation/controlled/test_controlled_report.py \
  -q

echo "=== 4. Frontend production build ==="
(cd frontend && npm run build)

echo "=== Done. To run backend DB tests, pass an isolated PostgreSQL DATABASE_URL: ==="
echo "createdb memory_phase6_verify && (cd backend && DATABASE_URL=postgresql+psycopg2:///memory_phase6_verify LLM_PROVIDER=ollama .venv/bin/python -m pytest -q -rs)"
