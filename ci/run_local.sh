#!/usr/bin/env bash
set -euo pipefail

# Run every local CI check available on the developer workstation.
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

echo "=== [1/6] Workflow template sync ==="
uv run --locked python -I ci/sync_workflows.py --check

echo "=== [2/6] Python lint, format & strict typecheck ==="
make py-lint

echo "=== [3/6] Python unit tests (pytest -m unit, strict=true) ==="
make py-unit-test

echo "=== [4/6] Governance gates (budget, jupytext, identifier) ==="
make py-gates

echo "=== [5/6] Shell lint & syntax ==="
make shell-lint

echo "=== [6/6] OpenTofu format & optional local scanners ==="
if command -v tofu >/dev/null 2>&1; then
  tofu fmt -check -recursive infra/
fi
for tool in tflint opa gitleaks trivy actionlint zizmor; do
  if command -v "$tool" >/dev/null 2>&1; then
    echo "  found optional scanner: $tool"
  else
    echo "  skipped (not installed locally; runs in CI): $tool"
  fi
done
echo "Local CI checks finished."
