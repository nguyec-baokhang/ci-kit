#!/usr/bin/env bash
set -euo pipefail

# Discover and lint tracked shell scripts under PATHS:
#   - sh/bash scripts: shellcheck + optional shfmt
#   - zsh scripts: zsh -n syntax check (never falsely fed into shellcheck)

PATHS="${PATHS:-.}"
SHELLCHECK_SEVERITY="${SHELLCHECK_SEVERITY:-warning}"
SHFMT="${SHFMT:-true}"
SHFMT_ARGS="${SHFMT_ARGS:--i 2 -ci}"
CHECK_ZSH="${CHECK_ZSH:-true}"

read -r -a pathspecs <<< "$PATHS"
sh_scripts=()
zsh_scripts=()

while IFS= read -r -d '' file; do
  [ -f "$file" ] || continue
  case "$file" in
    vendor/* | .venv/* | .git/*) continue ;;
  esac
  first_line=""
  IFS= read -r first_line < "$file" || true
  case "$file" in
    *.sh | *.bash)
      sh_scripts+=("$file")
      continue
      ;;
    *.zsh)
      zsh_scripts+=("$file")
      continue
      ;;
  esac
  if [[ "$first_line" == "#!"* ]]; then
    case "$first_line" in
      *zsh*) zsh_scripts+=("$file") ;;
      *bash* | *"/sh" | *" sh") sh_scripts+=("$file") ;;
    esac
  fi
done < <(git ls-files -z -- "${pathspecs[@]}")

rc=0
if [ "${#sh_scripts[@]}" -gt 0 ]; then
  if command -v shellcheck >/dev/null 2>&1; then
    echo "=== shellcheck (${#sh_scripts[@]} scripts) ==="
    shellcheck --severity="$SHELLCHECK_SEVERITY" -x "${sh_scripts[@]}" || rc=1
  else
    echo "WARN: shellcheck not installed; falling back to bash -n" >&2
    for s in "${sh_scripts[@]}"; do
      bash -n "$s" || rc=1
    done
  fi
  if [ "$SHFMT" = "true" ]; then
    if command -v shfmt >/dev/null 2>&1; then
      echo "=== shfmt (${#sh_scripts[@]} scripts) ==="
      read -r -a fmt_args <<< "$SHFMT_ARGS"
      shfmt -d "${fmt_args[@]}" "${sh_scripts[@]}" || rc=1
    else
      echo "WARN: shfmt not installed; skipping formatting diff" >&2
    fi
  fi
fi

if [ "$CHECK_ZSH" = "true" ] && [ "${#zsh_scripts[@]}" -gt 0 ]; then
  if command -v zsh >/dev/null 2>&1; then
    echo "=== zsh -n (${#zsh_scripts[@]} scripts) ==="
    for z in "${zsh_scripts[@]}"; do
      zsh -n "$z" || rc=1
    done
  else
    echo "WARN: zsh not installed; skipping zsh syntax check" >&2
  fi
fi

exit "$rc"
