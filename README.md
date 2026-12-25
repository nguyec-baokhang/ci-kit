# nguyec-baokhang/ci-kit

Standalone hardened reusable GitHub Actions CI suite exported from `ci/`.

See [ci/README.md](ci/README.md) for the architecture overview (including why `ci/sync_workflows.py` is required) and [ci/examples/](ci/examples/) for pinned `uses:` caller templates.

## Local Pre-Commit Secret Scanning (`.githooks`)

To catch leaked credentials **before** a commit ever enters local git history, enable the repository's tracked pre-commit hook once per clone:

```bash
git config core.hooksPath .githooks
```

### How It Works
- Scans staged changes on every `git commit` using the **exact same pinned `gitleaks` version and SHA-256 digest** defined in `ci/pins.json` (verified by `tests/test_ci_contracts.py`).
- Currently configured for **macOS (`arm64` and `x86_64`)**. The verified tarball is cached under `~/.cache/ci-kit/gitleaks/<version>/` and re-verified against its SHA-256 on every run.
- Secret values are redacted (`--redact`); on a finding, the hook blocks the commit and prints only `RuleID`, `File`, and `Line`.
- Verify it is active with:
  ```bash
  git config --get core.hooksPath
  # expected: .githooks
  ```
