#!/usr/bin/env bash
# Fail-closed Doppler OIDC / Service Token trusted-ref gate.
#
# Decides whether the current GitHub Actions job may fetch secrets from Doppler:
#   - Allows `schedule` (always), or `push` / `workflow_dispatch` on the default branch
#     or on a `vMAJOR.MINOR.PATCH` tag verified as an ancestor of the default branch.
#   - Refuses `pull_request` (including forks), feature branches, shallow/unverifiable tags,
#     and unknown events when `TRUSTED_ONLY=true`.
#   - Outputs `mode=<oidc|token|none>` and `untrusted-tag=<true|false>` to `$GITHUB_OUTPUT`.

set -euo pipefail

mode=none
skip=""
untrusted_tag=false
trusted=false

shopt -u nocasematch nocaseglob

trusted_only_lc=$(printf '%s' "${TRUSTED_ONLY:-}" | tr '[:upper:]' '[:lower:]')
case "$trusted_only_lc" in
  true) TRUSTED_ONLY=true ;;
  false) TRUSTED_ONLY=false ;;
  *)
    echo "::error title=Doppler::trusted-refs-only must be true or false"
    exit 1
    ;;
esac

required_lc=$(printf '%s' "${REQUIRED:-false}" | tr '[:upper:]' '[:lower:]')
case "$required_lc" in
  true) REQUIRED=true ;;
  false) REQUIRED=false ;;
  *)
    echo "::error title=Doppler::required must be true or false"
    exit 1
    ;;
esac

case "${EVENT:-}" in
  schedule)
    trusted=true
    ;;
  push | workflow_dispatch)
    if [ -n "${DEFAULT_BRANCH:-}" ] && [ "${REF:-}" = "refs/heads/${DEFAULT_BRANCH}" ]; then
      trusted=true
    elif [[ "${REF:-}" =~ ^refs/tags/v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
      if [ "$TRUSTED_ONLY" = "true" ]; then
        verdict=unknown
        if [ -n "${DEFAULT_BRANCH:-}" ] \
          && [ -n "${GITHUB_WORKSPACE:-}" ] \
          && [ -n "${GITHUB_SHA:-}" ] \
          && git -C "$GITHUB_WORKSPACE" rev-parse --verify --quiet "refs/remotes/origin/${DEFAULT_BRANCH}^{commit}" >/dev/null 2>&1 \
          && git -C "$GITHUB_WORKSPACE" rev-parse --verify --quiet "${GITHUB_SHA}^{commit}" >/dev/null 2>&1 \
          && [ "$(git -C "$GITHUB_WORKSPACE" rev-parse --is-shallow-repository 2>/dev/null)" = "false" ]; then
          rc=0
          git -C "$GITHUB_WORKSPACE" merge-base --is-ancestor "$GITHUB_SHA" "refs/remotes/origin/${DEFAULT_BRANCH}" >/dev/null 2>&1 || rc=$?
          case "$rc" in
            0) verdict=in ;;
            1) verdict=out ;;
          esac
        fi
        case "$verdict" in
          in) trusted=true ;;
          out) trusted=false ;;
          *)
            trusted=false
            echo "::notice title=Doppler::tag ${REF} could not be verified against default branch history (missing checkout, shallow clone, or git error); refusing secrets"
            ;;
        esac
      else
        trusted=true
      fi
    fi
    ;;
  *)
    trusted=false
    ;;
esac

if [ "${IS_FORK:-false}" = "true" ]; then
  skip="pull request from a fork"
elif [ "$TRUSTED_ONLY" = "true" ] && [ "$trusted" != "true" ]; then
  skip="${EVENT:-unknown} on ${REF:-unknown} is not a trusted ref (default branch, verified vN.N.N tag, or schedule)"
  case "${REF:-}" in refs/tags/*) untrusted_tag=true ;; esac
elif [ -n "${IDENTITY_ID:-}" ]; then
  mode=oidc
elif [ -n "${TOKEN:-}" ]; then
  mode=token
fi

if [ -n "$skip" ]; then
  echo "::notice title=Doppler::${skip} - no secrets are fetched"
fi

if [ "$mode" != "none" ] && { [ -z "${PROJECT:-}" ] || [ -z "${CONFIG:-}" ]; }; then
  echo "::error title=Doppler::doppler-project and doppler-config are required when authenticating"
  exit 1
fi

if [ "$mode" = "none" ] && [ -z "$skip" ]; then
  if [ "$REQUIRED" = "true" ]; then
    echo "::error title=Doppler::no doppler-identity-id and no DOPPLER_TOKEN configured"
    exit 1
  fi
  echo "::notice title=Doppler::not configured (no identity-id, no DOPPLER_TOKEN) - continuing without CI secrets"
fi

{
  echo "mode=${mode}"
  echo "untrusted-tag=${untrusted_tag}"
} >>"$GITHUB_OUTPUT"
echo "Doppler auth mode: ${mode}"
