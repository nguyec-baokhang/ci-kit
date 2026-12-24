# Reusable Hardened CI Toolkit (`ci/`)

This directory is the portable single source of truth for hardened, SHA-pinned GitHub Actions CI workflows across `hermes-agent` and any other repository you want to plug in.

## Layout

- `pins.json` — 40-char commit-pinned GitHub Actions (`# vX.Y.Z`) and 64-hex SHA-256 checksums for `uv`, `tofu`, `tflint`, `opa`, `gitleaks`, `shellcheck`, and `shfmt`.
- `locks/semgrep.txt` — `--require-hashes --no-deps --only-binary=:all:` wheel lock for `semgrep`.
- `scripts/` — reusable shell/Python primitives (`fetch_release.sh`, `runner_guard.sh`, `gitleaks_scan.sh`, `semgrep_report.py`, `shell_lint.sh`, `ci_gate.py`).
- `templates/` — workflow templates compiled into `.github/workflows/reusable-*.yml` by `sync_workflows.py`.
- `sync_workflows.py` — `--write` regenerates `.github/workflows/reusable-*.yml`; `--check` fails CI on drift.
- `export_standalone.py` — exports `ci/`, reusable workflows, `dependabot.yml`, and contract tests into a standalone repository.
- `run_local.sh` — runs the local verification ladder on a developer machine.
- `examples/` — copy-paste caller workflows (`caller-python-only.yml`, `caller-fullstack-iac.yml`).

## Hardening Layers Included

1. `step-security/harden-runner` (`disable-sudo: true`, explicit `host:port` egress allowlists) on every job.
2. `persist-credentials: false`, explicit `timeout-minutes`, PR `concurrency` cancellation, weekly `schedule`, zero `${{ ... }}` interpolation in `run:`.
3. SHA-256 verified binary installer (`fetch_release.sh`) with cache re-verification for `uv`, `tofu`, `tflint`, `opa`, `gitleaks`, `shellcheck`, and `shfmt`.
4. `uv lock --check` + **`uv audit --locked`** (single Rust binary, native SARIF upload on public/GHAS repos, hard-blocking on all repos).
5. Canary + base-SHA config-isolated Gitleaks (MIT binary, zero org license requirement).
6. Hash-locked Semgrep SAST (`p/python`, `p/secrets`, `p/github-actions`) with isolated `semgrep.dev:443` egress allowlist and redacted reporting.
7. Auto-adapting GitHub Advanced Security (`advanced-security: "auto"`): runs CodeQL (`security-extended`), `dependency-review` (`comment-summary-in-pr: never`), and SARIF uploads on public repos; skips cleanly with a step summary on private repos without GHAS while keeping all other scanners hard-blocking.
8. `tflint`, `trivy config` (`CRITICAL,HIGH` across HCL + Dockerfiles), `shellcheck` + `shfmt` + `zsh -n`, non-root Docker build smoke test (`id -u != 0`), and `actionlint` + `zizmor`.

## Spin Out Into a Standalone CI Repository

```bash
uv run --locked python -I ci/export_standalone.py --dest ../ci-kit --repo-slug your-org/ci-kit
```
