#!/usr/bin/env python3
"""Render or drift-check `.github/workflows/reusable-*.yml` from `ci/` single source of truth.

Option A (Dependabot-friendly action pins):
- `ci/sync_workflows.py` owns inlined scripts (`ci/scripts/`), lockfiles (`ci/locks/`),
  binary SHA-256 checksums (`ci/pins.json`), and workflow structure (`ci/templates/`).
- Dependabot owns external `uses: owner/repo@<sha> # vX.Y.Z` lines in `.github/workflows/*.yml`.
- `--check` normalizes action SHA/version pins when comparing rendered templates against
  generated workflows so Dependabot PRs pass without template drift, while
  `tests/test_ci_contracts.py` enforces valid SHA pins and cross-workflow consistency.
- `--write` preserves existing action pins from `.github/workflows/*.yml` by default so
  regenerating templates never downgrades a Dependabot-bumped action.
"""

import argparse
import json
import re
import sys
from pathlib import Path

_TOKEN_RE = re.compile(r"\{\{([A-Z0-9_]+):([A-Za-z0-9_]+)\}\}")
_USES_PIN_RE = re.compile(
    r"(uses:\s*)(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)"
    r"@(?P<sha>[0-9a-f]{40})(?P<comment>\s+#\s*v[^\r\n]*)"
)

_SNIPPET_FILES: dict[str, str] = {
    "RUNNER_GUARD": "scripts/runner_guard.sh",
    "FETCH_RELEASE": "scripts/fetch_release.sh",
    "GITLEAKS_SCAN": "scripts/gitleaks_scan.sh",
    "SHELL_LINT": "scripts/shell_lint.sh",
    "SEMGREP_REPORT": "scripts/semgrep_report.py",
    "CI_GATE": "scripts/ci_gate.py",
    "DOPPLER_GATE": "scripts/doppler_gate.sh",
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


def _normalize_action_pins(workflow_text: str) -> str:
    """Normalize SHA+version pins to action names so Dependabot bumps don't trigger drift."""
    return _USES_PIN_RE.sub(r"\1\g<action>@<DEPENDABOT_PIN>", workflow_text)


def collect_workflow_action_pins(workflows_dir: Path) -> dict[str, tuple[str, str]]:
    """Scan `.github/workflows/*.yml` and return `{action_name: (ref_with_sha, version)}`."""
    found: dict[str, tuple[str, str]] = {}
    if not workflows_dir.is_dir():
        return found
    for wf_path in sorted(workflows_dir.glob("*.yml")):
        text = wf_path.read_text(encoding="utf-8")
        for match in _USES_PIN_RE.finditer(text):
            action = match.group("action")
            sha = match.group("sha")
            version = match.group("comment").split("#", maxsplit=1)[1].strip()
            found.setdefault(action, (f"{action}@{sha}", version))
    return found


def absorb_action_pins(root: Path) -> bool:
    """Sync action SHA/version pins from `.github/workflows/*.yml` back into `ci/pins.json`."""
    pins_path = root / "ci" / "pins.json"
    pins = json.loads(pins_path.read_text(encoding="utf-8"))
    live_pins = collect_workflow_action_pins(root / ".github" / "workflows")
    changed = False
    for entry in pins["actions"].values():
        action_name = entry["ref"].split("@", maxsplit=1)[0]
        if action_name not in live_pins:
            continue
        live_ref, live_ver = live_pins[action_name]
        if entry["ref"] != live_ref or entry["version"] != live_ver:
            entry["ref"] = live_ref
            entry["version"] = live_ver
            changed = True
    if changed:
        pins_path.write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
    return changed


def render_template(
    template_text: str,
    ci_dir: Path,
    *,
    action_overrides: dict[str, tuple[str, str]] | None = None,
) -> str:
    """Substitute `ci/pins.json` and `ci/` script snippets into a workflow template."""
    pins = json.loads((ci_dir / "pins.json").read_text(encoding="utf-8"))
    actions: dict[str, dict[str, str]] = pins["actions"]
    binaries: dict[str, dict[str, str]] = pins["binaries"]
    versions: dict[str, str] = pins["versions"]
    overrides = action_overrides or {}

    snippets = {
        key: _strip_shebang((ci_dir / rel).read_text(encoding="utf-8"))
        for key, rel in _SNIPPET_FILES.items()
    }

    def _replace(match: re.Match[str]) -> str:
        kind, name = match.group(1), match.group(2)
        if kind == "ACTION":
            entry = actions[name]
            action_name = entry["ref"].split("@", maxsplit=1)[0]
            if action_name in overrides:
                ref, version = overrides[action_name]
                return f"{ref} # {version}"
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


def sync_workflows(
    root: Path,
    *,
    check_only: bool,
    reset_action_pins: bool = False,
) -> list[str]:
    """Generate or check all `ci/templates/*.yml.tmpl` against `.github/workflows/*.yml`."""
    ci_dir = root / "ci"
    tmpl_dir = ci_dir / "templates"
    out_dir = root / ".github" / "workflows"
    out_dir.mkdir(parents=True, exist_ok=True)

    drift: list[str] = []
    templates = sorted(tmpl_dir.glob("*.yml.tmpl"))
    if not templates:
        return [f"No workflow templates found in {tmpl_dir}"]

    live_pins = {} if reset_action_pins else collect_workflow_action_pins(out_dir)

    for tmpl_path in templates:
        target_name = tmpl_path.name.removesuffix(".tmpl")
        target_path = out_dir / target_name
        expected = render_template(
            tmpl_path.read_text(encoding="utf-8"),
            ci_dir,
            action_overrides=live_pins,
        )
        if check_only:
            if not target_path.exists():
                drift.append(f"Missing generated workflow: {target_path.relative_to(root)}")
            else:
                actual_norm = _normalize_action_pins(target_path.read_text(encoding="utf-8"))
                expected_norm = _normalize_action_pins(expected)
                if actual_norm != expected_norm:
                    drift.append(
                        f"Drift detected in {target_path.relative_to(root)}; "
                        "run: uv run --locked python -I ci/sync_workflows.py --write"
                    )
        else:
            target_path.write_text(expected, encoding="utf-8")
    return drift


def main(argv: list[str] | None = None) -> int:
    """Run workflow template rendering (`--write`), drift check (`--check`), or pin absorb."""
    parser = argparse.ArgumentParser(description="Render or check reusable GitHub Actions YAML.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Render templates to .github/workflows.")
    mode.add_argument("--check", action="store_true", help="Fail if generated workflows drift.")
    mode.add_argument(
        "--absorb-action-pins",
        action="store_true",
        help="Sync Dependabot-updated action pins from .github/workflows/ into ci/pins.json.",
    )
    parser.add_argument(
        "--reset-action-pins",
        action="store_true",
        help="With --write, overwrite action pins from ci/pins.json.",
    )
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if args.absorb_action_pins:
        changed = absorb_action_pins(root)
        status = "updated ci/pins.json" if changed else "ci/pins.json already up to date"
        print(f"sync_workflows: {status}.")
        return 0

    drift = sync_workflows(
        root,
        check_only=args.check,
        reset_action_pins=args.reset_action_pins,
    )
    if drift:
        for line in drift:
            print(line, file=sys.stderr)
        return 1
    action = "verified" if args.check else "rendered"
    print(f"sync_workflows: {action} reusable workflow files cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
