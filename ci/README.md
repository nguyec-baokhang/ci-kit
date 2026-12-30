# Reusable Hardened CI Toolkit (`ci/`)

This directory is the portable single source of truth for hardened, SHA-pinned GitHub Actions CI workflows across Python, Go, OpenTofu, and Shell repositories.

## Architecture: Why `sync_workflows.py` Is Required

GitHub Actions reusable workflows (`workflow_call`) have a strict constraint when invoked by external repositories:
- A reusable workflow **cannot** execute local `./` helper scripts or `./.github/actions/*` from `ci-kit`, because `./` resolves against the **calling** repository's checkout.
- Referencing `nguyec-baokhang/ci-kit/.github/actions/...@main` would break immutability—any push to `main` would silently mutate every caller's SHA-pinned pipeline without a Dependabot PR.

Therefore, shared shell/Python primitives (`runner_guard.sh`, `fetch_release.sh`, `gitleaks_scan.sh`, `ci_gate.py`, `doppler_gate.sh`, `locks/semgrep.txt`) and binary SHA-256 digests **must be inlined** into each `.github/workflows/reusable-*.yml` file.

`ci/sync_workflows.py` keeps that maintainable:
1. Edit a script, lockfile, or binary checksum **once** in `ci/`.
2. Run `uv run --locked python -I ci/sync_workflows.py --write` to compile all `.github/workflows/reusable-*.yml` files.
3. CI runs `--check` to guarantee zero drift.
4. **Dependabot-friendly action pins**: Dependabot owns external `uses: owner/repo@<sha> # vX.Y.Z` lines in `.github/workflows/*.yml`. `--check` ignores action SHA/version changes so Dependabot PRs never cause false template drift, while `tests/test_ci_contracts.py` enforces valid 40-char SHA pins and cross-workflow pin consistency. `--write` preserves live action pins by default, and `--absorb-action-pins` syncs them back into `ci/pins.json`.

## Layout

- `pins.json` — 40-char commit-pinned GitHub Actions (`# vX.Y.Z`) and 64-hex SHA-256 checksums for `uv`, `golangci_lint`, `tofu`, `tflint`, `opa`, `gitleaks`, `shellcheck`, and `shfmt`.
- `locks/semgrep.txt` — `--require-hashes --no-deps --only-binary=:all:` wheel lock for `semgrep`.
- `scripts/` — reusable shell/Python primitives (`fetch_release.sh`, `runner_guard.sh`, `gitleaks_scan.sh`, `semgrep_report.py`, `shell_lint.sh`, `ci_gate.py`, `doppler_gate.sh`).
- `templates/` — workflow templates compiled into `.github/workflows/reusable-*.yml` (`reusable-python-ci.yml`, `reusable-go-ci.yml`, `reusable-tofu-ci.yml`, `reusable-shell-ci.yml`, `reusable-security-ci.yml`).
- `sync_workflows.py` — `--write` regenerates `.github/workflows/reusable-*.yml`; `--check` fails CI on drift; `--absorb-action-pins` syncs Dependabot bumps into `pins.json`.
- `export_standalone.py` — exports `ci/`, reusable workflows, `.github/actions/`, `dependabot.yml`, and contract tests into a standalone repository.
- `examples/` — copy-paste caller workflows (`caller-python-only.yml`, `caller-go-only.yml`, `caller-fullstack-iac.yml`) and consumer `dependabot.yml`.
- `fixture/` (at repo root) — minimal Python, Go, and OpenTofu/OPA projects exercised end-to-end by `.github/workflows/ci.yml` on every PR.

## Hardening Layers Included

1. `step-security/harden-runner` (`disable-sudo: true`, explicit `host:port` egress allowlists) first on every job.
2. `permissions: {}` at workflow top level; `ALLOWED_WRITES` contract allowlist for every non-read job permission; `persist-credentials: false`; explicit `timeout-minutes`; zero `${{ ... }}` interpolation in `run:`.
3. SHA-256 verified binary installer (`fetch_release.sh`) with cache re-verification for `uv`, `golangci-lint`, `tofu`, `tflint`, `opa`, `gitleaks`, `shellcheck`, and `shfmt`.
4. **Doppler OIDC trusted-ref gate** (`doppler_gate.sh` & `.github/actions/doppler-secrets`): fetches secrets only on `schedule` or `push`/`workflow_dispatch` on the default branch or a `vMAJOR.MINOR.PATCH` tag verified as an ancestor of the default branch—never on PRs or forks.
5. **Isolated SARIF uploads**: scan jobs (`gitleaks`, `dependency-audit`, `semgrep`) hold only `contents: read` and pass SARIF artifacts to a separate `upload-sarif` job (`security-events: write`) that checks out no code.
6. Auto-adapting GitHub Advanced Security (`advanced-security: "auto"`): CodeQL (`security-extended`), `dependency-review`, SARIF uploads, and optional OpenSSF Scorecard on public repos.
7. Go CI (`reusable-go-ci.yml`): `gofmt`, `go vet`, `go mod verify`, SHA-256 verified `golangci-lint`, race-tested matrix with optional coverage threshold, and `govulncheck`.
8. OpenTofu & OPA CI (`reusable-tofu-ci.yml`): `tofu fmt`/`validate`/`test`, `tflint`, `trivy config`, `opa fmt`/`check --strict`/`test`, and an optional default-branch-only `tofu plan` job authenticated via Doppler OIDC.
