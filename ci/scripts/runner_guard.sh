#!/usr/bin/env bash
set -u

# Validates egress-policy inputs and refuses untrusted self-hosted runners.

validate_egress_policies() {
  local bad=0
  check_policy() {
    if [ "$2" = "set" ] && [ "$3" != "audit" ] && [ "$3" != "block" ]; then
      echo "::error title=egress policy::the $1 input must be exactly 'audit' or 'block' (got ${#3} chars)"
      bad=1
    fi
  }
  check_policy egress-policy "${POLICY_EGRESS_POLICY+set}" "${POLICY_EGRESS_POLICY-}"
  check_policy semgrep-egress-policy "${POLICY_SEMGREP_EGRESS_POLICY+set}" "${POLICY_SEMGREP_EGRESS_POLICY-}"
  return "$bad"
}

refuse_untrusted_self_hosted() {
  local lower_val=""
  lower() {
    lower_val=$(printf '%sx' "$1" | tr '[:upper:]' '[:lower:]')
    lower_val=${lower_val%x}
  }
  lower "${RUNNER_ENV:-}"
  [ "$lower_val" = "github-hosted" ] && return 0

  lower "${EVENT_NAME:-}"
  case "$lower_val" in
    push | schedule | workflow_dispatch | release) ;;
    pull_request)
      lower "${HEAD_REPO:-}"
      local head_repo=$lower_val
      lower "${THIS_REPO:-}"
      if [ -z "$head_repo" ] || [ -z "$lower_val" ] || [ "$head_repo" != "$lower_val" ]; then
        echo "::error title=self-hosted runner::refusing fork or unnamed PR on self-hosted runner"
        return 1
      fi
      ;;
    *)
      echo "::error title=self-hosted runner::event '${EVENT_NAME:-}' is not allowlisted on self-hosted runner"
      return 1
      ;;
  esac
  lower "${ALLOW_SELF_HOSTED:-false}"
  if [ "$lower_val" != "true" ]; then
    echo "::error title=self-hosted runner::set allow-self-hosted: true to attest ephemeral isolated runner"
    return 1
  fi
  return 0
}
