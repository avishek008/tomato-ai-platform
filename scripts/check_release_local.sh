#!/usr/bin/env bash
# Run only against a local development database and Redis.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "${1:-}" != "--run-mock" ]]; then
  echo "Usage: bash scripts/check_release_local.sh --run-mock"
  exit 2
fi
unset TOMATO_ADMIN_TOKEN TOMATO_EVAL_TEAM_KEY
export PROVIDER_MODE=mock HF_HUB_OFFLINE=1
echo "Checking Python environment and database revision"
python -m pip check
python -m alembic current
python -m alembic heads
echo "Running backend tests"
RUN_CACHE_E2E=1 RUN_CONCURRENCY_TESTS=1 python -m pytest tests/ -q --tb=short
echo "Running frontend tests and production build"
(cd frontend && npm test && npm run build)
echo "Checking evaluation round trip"
python -m scripts.check_evaluation_e2e --run-mock
echo "Measuring local HTTP latency and checking settlement"
python -m scripts.check_gateway_performance --run-mock
git diff --check
git diff --cached --check
git status --short
echo "PASS local checks. Compare Alembic current and heads above."
