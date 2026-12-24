#!/usr/bin/env python3
"""Export the portable `ci/` toolkit into a standalone reusable-CI repository."""

import argparse
import shutil
from pathlib import Path

_SELF_CI_WORKFLOW = """name: CI

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

permissions: {}

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  verify-kit:
    name: Verify reusable CI kit
    runs-on: ubuntu-latest
    timeout-minutes: 10
    permissions:
      contents: read
    steps:
      - name: Harden runner
        uses: step-security/harden-runner@aebdcf6156ab6691adf63218240e476564a1ed4c # v2.23.0
        with:
          egress-policy: block
          allowed-endpoints: >-
            api.github.com:443 files.pythonhosted.org:443 github.com:443
            objects.githubusercontent.com:443 pypi.org:443
            release-assets.githubusercontent.com:443
            results-receiver.actions.githubusercontent.com:443
          disable-sudo: true
          disable-telemetry: true

      - name: Checkout
        uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false

      - name: Setup Python
        uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7.1.0
        with:
          python-version: "3.14"

      - name: Check workflow sync and contracts
        run: |
          set -euo pipefail
          python -I ci/sync_workflows.py --check
          python -m pip install pytest ruamel.yaml
          pytest tests/test_ci_contracts.py
"""


def export_standalone(source_root: Path, dest_dir: Path, *, repo_slug: str) -> None:
    """Copy `ci/`, reusable workflows, dependabot, and contract tests into `dest_dir`."""
    dest = dest_dir.resolve()
    dest.mkdir(parents=True, exist_ok=True)

    # Copy ci/ tree (excluding __pycache__)
    dest_ci = dest / "ci"
    if dest_ci.exists():
        shutil.rmtree(dest_ci)
    shutil.copytree(
        source_root / "ci",
        dest_ci,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    # Copy generated reusable workflows
    dest_wf = dest / ".github" / "workflows"
    dest_wf.mkdir(parents=True, exist_ok=True)
    for wf in sorted((source_root / ".github" / "workflows").glob("reusable-*.yml")):
        shutil.copy2(wf, dest_wf / wf.name)
    (dest_wf / "ci.yml").write_text(_SELF_CI_WORKFLOW, encoding="utf-8")

    dep_src = source_root / ".github" / "dependabot.yml"
    if dep_src.exists():
        shutil.copy2(dep_src, dest / ".github" / "dependabot.yml")

    dest_tests = dest / "tests"
    dest_tests.mkdir(parents=True, exist_ok=True)
    contract_src = source_root / "tests" / "test_ci_contracts.py"
    if contract_src.exists():
        shutil.copy2(contract_src, dest_tests / "test_ci_contracts.py")

    readme = (
        f"# {repo_slug}\n\n"
        "Standalone GYST-hardened reusable GitHub Actions CI suite exported from `ci/`.\n\n"
        "See `ci/README.md` and `ci/examples/` for pinned `uses:` caller templates.\n"
    )
    (dest / "README.md").write_text(readme, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Export `ci/` as a standalone GitHub Actions repository."""
    parser = argparse.ArgumentParser(description="Export portable ci/ toolkit as standalone repo.")
    parser.add_argument("--source", type=Path, default=Path.cwd())
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--repo-slug", default="your-org/ci-kit")
    args = parser.parse_args(argv)

    export_standalone(args.source.resolve(), args.dest.resolve(), repo_slug=args.repo_slug)
    print(f"Exported standalone CI repository to: {args.dest.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
