#!/usr/bin/env bash
set -euo pipefail

# Base-SHA config-isolated Gitleaks secret scan with runtime-assembled AWS key canary verification.
# Prints strictly redacted location metadata (RuleID, File, StartLine, Entropy, Commit).

scope=${GITLEAKS_SCOPE:-pr-commits}
case "$scope" in
  pr-commits | all-refs) ;;
  *)
    echo "::error title=gitleaks-scope::must be 'pr-commits' or 'all-refs'"
    exit 1
    ;;
esac

log_opts="--all"
tree=false
scan_args="--redact --no-banner --exit-code 1"
safe_re='^[A-Za-z0-9_./-]+$'
workspace="${GITHUB_WORKSPACE:-$PWD}"

if [ "${EVENT_NAME-}" = "pull_request" ]; then
  sha_re='^([0-9a-f]{40}|[0-9a-f]{64})$'
  for sha in "${BASE_SHA-}" "${HEAD_SHA-}"; do
    [[ "$sha" =~ $sha_re ]] || {
      echo "::error title=gitleaks-scope::invalid PR commit SHA"
      exit 1
    }
    git cat-file -e "${sha}^{commit}" 2>/dev/null || {
      echo "::error title=gitleaks-scope::commit ${sha:0:12} missing from clone"
      exit 1
    }
  done
  if [ "$scope" = "pr-commits" ]; then
    log_opts="${BASE_SHA}..${HEAD_SHA}"
    tree=true
  fi
  cfg_dir="${RUNNER_TEMP:?}/gitleaks-base-config"
  [[ "$cfg_dir" =~ $safe_re ]] || exit 1
  rm -rf "$cfg_dir"
  mkdir -p "$cfg_dir/ignore"
  if [ "$(git cat-file -t "${BASE_SHA}:.gitleaks.toml" 2>/dev/null || true)" = "blob" ]; then
    git show "${BASE_SHA}:.gitleaks.toml" >"$cfg_dir/gitleaks.toml"
  else
    printf 'title = "gitleaks defaults"\n\n[extend]\nuseDefault = true\n' >"$cfg_dir/gitleaks.toml"
  fi
  has_base_ignore=false
  if [ "$(git cat-file -t "${BASE_SHA}:.gitleaksignore" 2>/dev/null || true)" = "blob" ]; then
    git show "${BASE_SHA}:.gitleaksignore" >"$cfg_dir/ignore/.gitleaksignore"
    has_base_ignore=true
  else
    : >"$cfg_dir/ignore/.gitleaksignore"
  fi
  git diff --quiet "$BASE_SHA" "$HEAD_SHA" -- .gitleaks.toml .gitleaksignore ||
    echo "::warning title=gitleaks::PR modifies .gitleaks.toml/.gitleaksignore; using base commit copy"
  rm -f "$workspace/.gitleaksignore"
  if [ "$has_base_ignore" = "true" ]; then
    cp "$cfg_dir/ignore/.gitleaksignore" "$workspace/.gitleaksignore"
  fi
  scan_args="$scan_args --gitleaks-ignore-path=$cfg_dir/ignore --config=$cfg_dir/gitleaks.toml"
elif [ -f "$workspace/.gitleaks.toml" ]; then
  [[ "$workspace" =~ $safe_re ]] || exit 1
  scan_args="$scan_args --config=$workspace/.gitleaks.toml"
fi

# Canary check: assemble an AWS-shaped key at runtime and assert gitleaks exits 1 on it.
read -r -a args <<<"$scan_args"
canary="$(mktemp -d)"
report_dir="$(mktemp -d)"
trap 'rm -rf "$canary" "$report_dir"' EXIT
git init -q "$canary"
printf 'clean\n' >"$canary/clean.txt"
git -C "$canary" add clean.txt
git -C "$canary" -c user.email=ci@example.invalid -c user.name=ci commit -q -m clean
printf 'aws_access_key_id = %s%s\naws_secret_access_key = %s\n' \
  AKIA IOSFODNN7EXAMPLE 'wJalrXUtnFEMI/K7MDENG/bPxRfiCYzq3x9KpZmQ' >"$canary/planted.txt"
git -C "$canary" add planted.txt
git -C "$canary" -c user.email=ci@example.invalid -c user.name=ci commit -q -m planted

must_catch() {
  local label="$1"
  shift
  local status=0
  "$@" >/dev/null 2>&1 || status=$?
  if [ "$status" -ne 1 ]; then
    echo "::error title=gitleaks::canary failed for ${label} scan (exit ${status})"
    exit 1
  fi
}

must_catch "all-refs" gitleaks git "${args[@]}" --report-format sarif --report-path "$report_dir/all.sarif" --log-opts="--all" "$canary"
if [ "$tree" = "true" ]; then
  canary_range="$(git -C "$canary" rev-parse HEAD~1)..$(git -C "$canary" rev-parse HEAD)"
  must_catch "pr-range" gitleaks git "${args[@]}" --report-format sarif --report-path "$report_dir/range.sarif" --log-opts="$canary_range" "$canary"
  must_catch "working-tree" gitleaks dir "${args[@]}" "$canary"
fi

scan_rc=0
gitleaks git "${args[@]}" --report-format json --report-path gitleaks-history.json --log-opts="$log_opts" . || scan_rc=$?
if [ "$tree" = "true" ]; then
  gitleaks dir "${args[@]}" --report-format json --report-path gitleaks-working-tree.json . || scan_rc=$?
fi

python3 -I - gitleaks-history.json gitleaks-working-tree.json <<'PY'
import json, sys
from pathlib import Path

def esc(v: object) -> str:
    return json.dumps(str(v), ensure_ascii=True)[1:-1]

findings = []
for name in sys.argv[1:]:
    p = Path(name)
    if not p.is_file():
        continue
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, list):
        findings.extend(d for d in data if isinstance(d, dict))

for item in findings[:100]:
    commit = item.get("Commit")
    suffix = f" Commit={esc(str(commit)[:7])}" if commit else ""
    print(
        f"RuleID={esc(item.get('RuleID', ''))} "
        f"File={esc(item.get('File', ''))} "
        f"StartLine={esc(item.get('StartLine', ''))} "
        f"Entropy={esc(item.get('Entropy', ''))}{suffix}"
    )
PY

if [ "${UPLOAD_SARIF:-false}" = "true" ]; then
  sarif_args=()
  skip_next=false
  for a in "${args[@]}"; do
    if [ "$skip_next" = "true" ]; then
      skip_next=false
      continue
    fi
    if [ "$a" = "--exit-code" ]; then
      skip_next=true
      continue
    fi
    sarif_args+=("$a")
  done
  gitleaks git "${sarif_args[@]}" --exit-code 0 --report-format sarif --report-path gitleaks.sarif --log-opts="$log_opts" .
fi

exit "$scan_rc"
