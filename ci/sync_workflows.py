#!/usr/bin/env python3
"""Render or drift-check `.github/workflows/reusable-*.yml` from `ci/` single source of truth."""

import argparse
import json
import re
import sys
from pathlib import Path

_TOKEN_RE = re.compile(r"\{\{([A-Z0-9_]+):([A-Za-z0-9_]+)\}\}")

_SNIPPET_FILES: dict[str, str] = {
    "RUNNER_GUARD": "scripts/runner_guard.sh",
    "FETCH_RELEASE": "scripts/fetch_release.sh",
    "GITLEAKS_SCAN": "scripts/gitleaks_scan.sh",
    "SHELL_LINT": "scripts/shell_lint.sh",
    "SEMGREP_REPORT": "scripts/semgrep_report.py",
    "CI_GATE": "scripts/ci_gate.py",
    "SEMGREP_LOCK": "locks/semgrep.txt",
}


def _strip_shebang(content: str) -> str:
    lines = content.splitlines()
    if lines and lines[0].startswith("#!"):
        lines = lines[1:]
    while lines and not lines[0].strip():
        lines = lines[1:]
    return "\n".join(lines).rstrip()


def _indent(content: str, spaces: int) -> str:
    pad = " " * spaces
    return "\n".join(f"{pad}{line}" if line else "" for line in content.splitlines())


def render_template(template_text: str, ci_dir: Path) -> str:
    """Substitute `ci/pins.json` and `ci/` script snippets into a workflow template."""
    pins = json.loads((ci_dir / "pins.json").read_text(encoding="utf-8"))
    actions: dict[str, dict[str, str]] = pins["actions"]
    binaries: dict[str, dict[str, str]] = pins["binaries"]
    versions: dict[str, str] = pins["versions"]

    snippets = {
        key: _strip_shebang((ci_dir / rel).read_text(encoding="utf-8"))
        for key, rel in _SNIPPET_FILES.items()
    }

    def _replace(match: re.Match[str]) -> str:
        kind, name = match.group(1), match.group(2)
        if kind == "ACTION":
            entry = actions[name]
            return f"{entry['ref']} # {entry['version']}"
        if kind == "BIN_VER":
            return binaries[name]["version"]
        if kind == "BIN_SHA":
            return binaries[name]["sha256"]
        if kind == "VER":
            return versions[name]
        if kind.startswith("INDENT_"):
            spaces = int(kind.split("_", maxsplit=1)[1])
            return _indent(snippets[name], spaces)
        msg = f"Unknown template placeholder: {{{{{kind}:{name}}}}}"
        raise ValueError(msg)

    rendered = _TOKEN_RE.sub(_replace, template_text)
    if "{{" in rendered and _TOKEN_RE.search(rendered):
        msg = "Unresolved template tokens remained after rendering."
        raise ValueError(msg)
    return rendered.rstrip() + "\n"


def sync_workflows(root: Path, *, check_only: bool) -> list[str]:
    """Generate or check all `ci/templates/*.yml.tmpl` against `.github/workflows/*.yml`."""
    ci_dir = root / "ci"
    tmpl_dir = ci_dir / "templates"
    out_dir = root / ".github" / "workflows"
    out_dir.mkdir(parents=True, exist_ok=True)

    drift: list[str] = []
    templates = sorted(tmpl_dir.glob("*.yml.tmpl"))
    if not templates:
        return [f"No workflow templates found in {tmpl_dir}"]

    for tmpl_path in templates:
        target_name = tmpl_path.name.removesuffix(".tmpl")
        target_path = out_dir / target_name
        expected = render_template(tmpl_path.read_text(encoding="utf-8"), ci_dir)
        if check_only:
            if not target_path.exists():
                drift.append(f"Missing generated workflow: {target_path.relative_to(root)}")
            elif target_path.read_text(encoding="utf-8") != expected:
                drift.append(
                    f"Drift detected in {target_path.relative_to(root)}; "
                    "run: uv run --locked python -I ci/sync_workflows.py --write"
                )
        else:
            target_path.write_text(expected, encoding="utf-8")
    return drift


def main(argv: list[str] | None = None) -> int:
    """Run workflow template rendering (`--write`) or drift verification (`--check`)."""
    parser = argparse.ArgumentParser(description="Render or check reusable GitHub Actions YAML.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Render templates to .github/workflows.")
    mode.add_argument("--check", action="store_true", help="Fail if generated workflows drift.")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    drift = sync_workflows(root, check_only=args.check)
    if drift:
        for line in drift:
            print(line, file=sys.stderr)
        return 1
    action = "verified" if args.check else "rendered"
    print(f"sync_workflows: {action} reusable workflow files cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
