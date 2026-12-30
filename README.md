# nguyec-baokhang/ci-kit

Standalone hardened reusable GitHub Actions CI suite exported from `ci/`.

See [ci/README.md](ci/README.md) for the architecture overview (including why `ci/sync_workflows.py` is required) and [ci/examples/](ci/examples/) for pinned `uses:` caller templates and a consumer `dependabot.yml`.

## Onboarding a Repo

### 1. One-Time Local Hook Setup (All Repos on This Machine)

`.githooks/pre-commit` is self-contained (all tool versions and SHA-256 digests are inlined). Point git globally at your local `ci-kit` clone once so every repository gets secret scanning with zero copying and zero pin drift:

```bash
git config --global core.hooksPath /path/to/ci-kit/.githooks
```

(Or configure per-clone inside a single repo with `git config core.hooksPath .githooks`.)

### 2. Add Two Files to the Target Repo

1. **Caller workflow** — copy a template from `ci/examples/` (`caller-python-only.yml`, `caller-go-only.yml`, or `caller-fullstack-iac.yml`) to `.github/workflows/ci.yml`.
2. **Pin to a 40-char `ci-kit` commit SHA** — resolve the release tag (or `main`) in `ci-kit` and replace `<40-char-commit-sha>`:
   ```bash
   git -C /path/to/ci-kit rev-parse v1.0.0^{commit}
   ```
3. **Dependabot** — copy [ci/examples/dependabot.yml](ci/examples/dependabot.yml) to `.github/dependabot.yml` and uncomment the ecosystems (`uv`, `gomod`, `terraform`) used by the repo so Dependabot keeps `ci-kit` and `harden-runner` pins current.

### 3. Post-Onboarding GitHub Settings Checklist

- [ ] **Branch ruleset (`main`)**: require pull requests and require the `CI green` status check before merging.
- [ ] **Code security & analysis**: enable Dependabot alerts, Dependabot security updates, and GitHub Advanced Security / Code Scanning if available (otherwise `advanced-security: "auto"` gracefully skips GHAS-only steps).
- [ ] **Doppler OIDC (optional)**: if using `reusable-tofu-ci.yml` (`plan: true`) or `.github/actions/doppler-secrets`, configure the Doppler OIDC provider and repo variables (`DOPPLER_PROJECT`, `DOPPLER_CONFIG`, `DOPPLER_IDENTITY`).

## Local Pre-Commit Hook (`.githooks`)

To catch leaked credentials **before** a commit ever enters local git history—and optionally run the exact same shell and Go linters used in CI—enable the repository's tracked pre-commit hook once per clone:

```bash
git config core.hooksPath .githooks
```

### Mandatory Secret Scanning (`gitleaks`)
- Scans staged changes on every `git commit` using the **exact same pinned `gitleaks` version and SHA-256 digest** defined in `ci/pins.json` (verified by `tests/test_ci_contracts.py`).
- Currently configured for **macOS (`arm64` and `x86_64`)**. Verified archives are cached under `~/.cache/ci-kit/<tool>/<version>/` and re-verified against their SHA-256 on every run before extracting to a private `0700` temp directory.
- Secret values are redacted (`--redact`); on a finding, the hook blocks the commit and prints only `RuleID`, `File`, and `Line`.

### Optional Local Linting (`shellcheck`, `shfmt`, `golangci-lint`, `ruff`)
Local linting is **off by default** so commits stay fast, and can be enabled per-clone or per-commit. It only runs when matching files (`.sh`/`.bash`/shell-shebang, `.go`, or `.py`/`.pyi`) are staged, using the exact SHA-256 pinned binaries from `ci/pins.json`:

```bash
# Enable shell (shellcheck + shfmt), Go (golangci-lint), and Python (ruff check + format)
git config ci-kit.preCommitLint true

# Or enable specific linters (comma-separated)
git config ci-kit.preCommitLint shell
git config ci-kit.preCommitLint go
git config ci-kit.preCommitLint python
git config ci-kit.preCommitLint shell,python

# Or override for a single commit
CI_KIT_PRECOMMIT_LINT=all git commit -m "feat: ..."
```

Verify your configuration with:
```bash
git config --get core.hooksPath        # expected: .githooks
git config --get ci-kit.preCommitLint  # optional: true | shell | go | python
```
