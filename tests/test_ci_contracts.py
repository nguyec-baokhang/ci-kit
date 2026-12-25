"""Contract tests enforcing hardened reusable CI invariants across `.github/`."""

import importlib.util
import json
import re
import shutil
from pathlib import Path
from types import ModuleType

import pytest
from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[1]
_SHA_PIN_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*@[0-9a-f]{40}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_EXPR_RE = re.compile(r"\$\{\{.*?\}\}")
_USES_PIN_RE = re.compile(
    r"^(?P<action>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*)"
    r"@(?P<sha>[0-9a-f]{40})\s+#\s*(?P<ver>v\S.*)$"
)

# Explicit allowlist for every job that widens permissions beyond `contents: read`.
# Any new write permission is a security review decision and must be recorded here.
ALLOWED_WRITES: dict[tuple[str, str], dict[str, str]] = {
    ("ci.yml", "fixture-tofu"): {
        "id-token": "write",
    },
    ("ci.yml", "security"): {
        "id-token": "write",
        "security-events": "write",
    },
    ("reusable-security-ci.yml", "upload-sarif"): {
        "security-events": "write",
    },
    ("reusable-security-ci.yml", "codeql"): {
        "security-events": "write",
    },
    ("reusable-security-ci.yml", "scorecard"): {
        "id-token": "write",
        "security-events": "write",
    },
    ("reusable-tofu-ci.yml", "plan"): {
        "id-token": "write",
    },
}

# Jobs explicitly permitted to hold `id-token: write` (must exclude pull_request).
ALLOWED_OIDC_JOBS: set[tuple[str, str]] = {
    ("ci.yml", "fixture-tofu"),
    ("ci.yml", "security"),
    ("reusable-security-ci.yml", "scorecard"),
    ("reusable-tofu-ci.yml", "plan"),
}


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"Unable to load module spec from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_workflow_files(root: Path) -> list[Path]:
    return sorted((root / ".github" / "workflows").glob("*.yml"))


def _load_action_files(root: Path) -> list[Path]:
    actions_dir = root / ".github" / "actions"
    if not actions_dir.is_dir():
        return []
    return sorted(actions_dir.glob("*/action.yml"))


def _assert_workflow_contracts(root: Path) -> None:
    yaml = YAML(typ="safe")
    wf_files = _load_workflow_files(root)
    assert wf_files, "Expected at least one workflow YAML file."

    seen_action_pins: dict[str, tuple[str, Path, int]] = {}

    for wf_path in wf_files:
        raw_text = wf_path.read_text(encoding="utf-8")
        doc = yaml.load(raw_text)
        assert isinstance(doc, dict), f"{wf_path}: workflow must parse to a dict."
        assert doc.get("permissions") == {}, f"{wf_path}: top-level permissions must be empty {{}}."

        triggers = doc.get("on") or {}
        assert "pull_request_target" not in triggers, (
            f"{wf_path}: pull_request_target is forbidden."
        )

        jobs = doc.get("jobs")
        assert isinstance(jobs, dict), f"{wf_path}: jobs must be a mapping."
        assert jobs, f"{wf_path}: workflow must define jobs."

        # Check raw lines for SHA pinning + version comment + cross-workflow consistency.
        for line_no, line in enumerate(raw_text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped.startswith(("uses:", "- uses:")):
                continue
            rhs = stripped.split("uses:", maxsplit=1)[1].strip()
            if rhs.startswith("./"):
                continue
            assert "@main" not in rhs and "@master" not in rhs, (
                f"{wf_path}:{line_no}: mutable branch ref is forbidden: {rhs}"
            )
            match = _USES_PIN_RE.match(rhs)
            assert match, (
                f"{wf_path}:{line_no}: action must be 40-char SHA-pinned with '# vX.Y.Z': {rhs}"
            )
            action = match.group("action")
            canonical = f"{action}@{match.group('sha')} # {match.group('ver').strip()}"
            if action in seen_action_pins:
                prev_pin, prev_path, prev_line = seen_action_pins[action]
                assert canonical == prev_pin, (
                    f"{wf_path}:{line_no}: inconsistent pin for {action}: "
                    f"got '{canonical}', expected '{prev_pin}' (from {prev_path.name}:{prev_line})."
                )
            else:
                seen_action_pins[action] = (canonical, wf_path, line_no)

        # Reusable workflows must gate every sibling job inside `ci-green`.
        if wf_path.name.startswith("reusable-"):
            assert "ci-green" in jobs, f"{wf_path.name}: reusable workflow must define ci-green."
            gate_needs = set(jobs["ci-green"].get("needs") or [])
            sibling_jobs = set(jobs.keys()) - {"ci-green"}
            assert gate_needs == sibling_jobs, (
                f"{wf_path.name}: ci-green needs {sorted(gate_needs)}, "
                f"expected all sibling jobs {sorted(sibling_jobs)}."
            )

            # Verify every declared workflow_call input is actually referenced.
            wc = triggers.get("workflow_call") or {}
            declared_inputs = wc.get("inputs") or {}
            for input_name, meta in declared_inputs.items():
                assert meta.get("description"), (
                    f"{wf_path.name}: input '{input_name}' must have a description."
                )
                assert f"inputs.{input_name}" in raw_text, (
                    f"{wf_path.name}: input '{input_name}' is declared but never referenced."
                )

        for job_name, job in jobs.items():
            assert isinstance(job, dict)
            assert "permissions" in job, f"{wf_path} ({job_name}): explicit permissions required."

            # Enforce ALLOWED_WRITES and ALLOWED_OIDC_JOBS.
            perms = job["permissions"] or {}
            allowed = ALLOWED_WRITES.get((wf_path.name, job_name), {})
            for scope, level in perms.items():
                if scope == "contents" and level == "read":
                    continue
                assert allowed.get(scope) == level, (
                    f"{wf_path.name} ({job_name}): permission '{scope}: {level}' "
                    "is not in ALLOWED_WRITES."
                )
            if perms.get("id-token") == "write":
                assert (wf_path.name, job_name) in ALLOWED_OIDC_JOBS, (
                    f"{wf_path.name} ({job_name}): unexpected id-token: write."
                )
                if "uses" not in job:
                    job_if = str(job.get("if", ""))
                    assert "github.event_name != 'pull_request'" in job_if, (
                        f"{wf_path.name} ({job_name}): OIDC job must exclude pull_request in `if:`."
                    )

            if "uses" in job:
                continue  # Reusable workflow caller job.

            assert "timeout-minutes" in job, f"{wf_path} ({job_name}): timeout-minutes required."
            steps = job.get("steps")
            assert isinstance(steps, list), f"{wf_path} ({job_name}): steps must be a list."
            assert steps, f"{wf_path} ({job_name}): steps required."

            # harden-runner must be step 0, or step 1 immediately after egress policy validation.
            harden_indices = [
                idx
                for idx, s in enumerate(steps)
                if isinstance(s, dict)
                and str(s.get("uses", "")).startswith("step-security/harden-runner@")
            ]
            assert harden_indices, f"{wf_path} ({job_name}): missing step-security/harden-runner."
            first_harden = harden_indices[0]
            if first_harden == 1:
                step0_name = str(steps[0].get("name", ""))
                assert step0_name.startswith("Validate egress policy"), (
                    f"{wf_path} ({job_name}): only egress policy validation may precede "
                    f"harden-runner (found '{step0_name}')."
                )
            else:
                assert first_harden == 0, (
                    f"{wf_path} ({job_name}): harden-runner must be first step "
                    f"(found at index {first_harden})."
                )
            assert (steps[first_harden].get("with") or {}).get("disable-sudo") is True, (
                f"{wf_path} ({job_name}): harden-runner must set disable-sudo: true."
            )

            for step in steps:
                if not isinstance(step, dict):
                    continue
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    assert (step.get("with") or {}).get("persist-credentials") is False, (
                        f"{wf_path} ({job_name}): checkout must set persist-credentials: false."
                    )
                run_cmd = step.get("run")
                if isinstance(run_cmd, str):
                    assert not _EXPR_RE.search(run_cmd), (
                        f"{wf_path} ({job_name}): shell injection risk; "
                        "pass dynamic values via env: instead of ${{ ... }} inside run:."
                    )

    # Also validate composite actions under .github/actions/.
    for action_path in _load_action_files(root):
        raw_text = action_path.read_text(encoding="utf-8")
        doc = yaml.load(raw_text)
        assert isinstance(doc, dict)
        for line_no, line in enumerate(raw_text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped.startswith(("uses:", "- uses:")):
                continue
            rhs = stripped.split("uses:", maxsplit=1)[1].strip()
            if rhs.startswith("./"):
                continue
            match = _USES_PIN_RE.match(rhs)
            assert match, f"{action_path}:{line_no}: action not SHA-pinned: {rhs}"
            action = match.group("action")
            canonical = f"{action}@{match.group('sha')} # {match.group('ver').strip()}"
            if action in seen_action_pins:
                prev_pin, prev_path, prev_line = seen_action_pins[action]
                assert canonical == prev_pin, (
                    f"{action_path}:{line_no}: inconsistent pin for {action}: "
                    f"got '{canonical}', expected '{prev_pin}' (from {prev_path.name}:{prev_line})."
                )
        for step in (doc.get("runs") or {}).get("steps") or []:
            if isinstance(step, dict) and isinstance(step.get("run"), str):
                assert not _EXPR_RE.search(step["run"]), (
                    f"{action_path}: shell injection risk in composite action run: block."
                )


@pytest.mark.unit
def test_reusable_workflows_are_in_sync_with_ci_toolkit() -> None:
    sync_mod = _load_module("sync_workflows", REPO_ROOT / "ci" / "sync_workflows.py")
    drift = sync_mod.sync_workflows(REPO_ROOT, check_only=True)
    assert drift == [], f"Reusable workflows out of sync: {drift}"


@pytest.mark.unit
def test_option_a_dependabot_action_bump_does_not_trigger_template_drift(tmp_path: Path) -> None:
    """Dependabot bumping an action SHA in `.github/workflows/` must pass sync --check."""
    shutil.copytree(REPO_ROOT / "ci", tmp_path / "ci")
    shutil.copytree(REPO_ROOT / ".github" / "workflows", tmp_path / ".github" / "workflows")

    wf_path = tmp_path / ".github" / "workflows" / "reusable-shell-ci.yml"
    original = wf_path.read_text(encoding="utf-8")
    bumped = original.replace(
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
        "actions/checkout@1111111111111111111111111111111111111111 # v7.9.9",
    )
    assert bumped != original
    wf_path.write_text(bumped, encoding="utf-8")

    sync_mod = _load_module("sync_workflows_opt_a", tmp_path / "ci" / "sync_workflows.py")
    assert sync_mod.sync_workflows(tmp_path, check_only=True) == []

    # Conversely, editing an actual workflow/script line MUST still trigger drift.
    broken = bumped.replace("Shell lint (shellcheck, shfmt, zsh)", "Shell lint mutated")
    wf_path.write_text(broken, encoding="utf-8")
    assert sync_mod.sync_workflows(tmp_path, check_only=True) != []


@pytest.mark.unit
def test_pins_json_uses_valid_shas_and_sha256_digests() -> None:
    pins = json.loads((REPO_ROOT / "ci" / "pins.json").read_text(encoding="utf-8"))
    for name, entry in pins["actions"].items():
        assert _SHA_PIN_RE.match(entry["ref"]), f"Invalid action SHA pin for {name}: {entry['ref']}"
        assert entry["version"].startswith("v"), f"Version must start with 'v' for {name}."
    for name, entry in pins["binaries"].items():
        assert _SHA256_RE.match(entry["sha256"]), f"Invalid SHA-256 for binary {name}."
    for required_bin in (
        "uv",
        "ruff",
        "golangci_lint",
        "tofu",
        "tflint",
        "opa",
        "gitleaks",
        "shellcheck",
        "shfmt",
        "actionlint",
        "zizmor",
    ):
        assert required_bin in pins["binaries"], f"Missing required binary pin: {required_bin}"


@pytest.mark.unit
def test_pre_commit_hook_matches_pinned_tools() -> None:
    hook = REPO_ROOT / ".githooks" / "pre-commit"
    assert hook.is_file(), "Expected .githooks/pre-commit to exist."
    assert hook.stat().st_mode & 0o111, ".githooks/pre-commit must be executable."

    pins = json.loads((REPO_ROOT / "ci" / "pins.json").read_text(encoding="utf-8"))
    text = hook.read_text(encoding="utf-8")
    for bin_key, prefix in (
        ("gitleaks", "GITLEAKS"),
        ("shellcheck", "SHELLCHECK"),
        ("shfmt", "SHFMT"),
        ("golangci_lint", "GOLANGCI_LINT"),
        ("ruff", "RUFF"),
    ):
        entry = pins["binaries"][bin_key]
        assert f'{prefix}_VERSION="{entry["version"]}"' in text
        assert f'{prefix}_DARWIN_ARM64_SHA256="{entry["darwin_arm64_sha256"]}"' in text
        assert f'{prefix}_DARWIN_X64_SHA256="{entry["darwin_x64_sha256"]}"' in text


@pytest.mark.unit
def test_all_workflows_satisfy_gyst_hardening_contracts() -> None:
    _assert_workflow_contracts(REPO_ROOT)


@pytest.mark.unit
def test_caller_jobs_grant_permissions_required_by_reusable_workflows() -> None:
    """GitHub Actions validates reusable-workflow permissions statically at startup.

    Every caller job must grant at least the union of permissions declared by all
    jobs in the called reusable workflow, or GitHub fails the run with startup_failure.
    """
    yaml = YAML(typ="safe")
    wf_dir = REPO_ROOT / ".github" / "workflows"
    docs = {p.name: yaml.load(p.read_text(encoding="utf-8")) for p in sorted(wf_dir.glob("*.yml"))}

    for caller_name, doc in docs.items():
        for job_name, job in (doc.get("jobs") or {}).items():
            uses = str(job.get("uses", ""))
            if not uses.startswith("./.github/workflows/"):
                continue
            target_name = uses.split("/")[-1]
            target_doc = docs[target_name]
            caller_perms = job.get("permissions") or {}

            required_perms: dict[str, str] = {}
            for target_job in (target_doc.get("jobs") or {}).values():
                for scope, level in (target_job.get("permissions") or {}).items():
                    if required_perms.get(scope) != "write":
                        required_perms[scope] = level

            for scope, req_level in required_perms.items():
                got_level = caller_perms.get(scope)
                ok = got_level == req_level or (got_level == "write" and req_level == "read")
                assert ok, (
                    f"{caller_name} ({job_name}) calls {target_name} which requires "
                    f"'{scope}: {req_level}', but caller only grants '{scope}: {got_level}'."
                )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("needs", "allow_skipped", "expected_failed"),
    [
        pytest.param(
            {"a": {"result": "success"}, "b": {"result": "success"}},
            set(),
            [],
            id="all-success",
        ),
        pytest.param(
            {"a": {"result": "success"}, "codeql": {"result": "skipped"}},
            {"codeql"},
            [],
            id="allowed-skip",
        ),
        pytest.param(
            {"a": {"result": "success"}, "gitleaks": {"result": "skipped"}},
            {"codeql"},
            ["gitleaks=skipped"],
            id="unexpected-skip-fails-closed",
        ),
        pytest.param(
            {"a": {"result": "cancelled"}, "b": {"result": "failure"}},
            set(),
            ["a=cancelled", "b=failure"],
            id="cancelled-and-failure-fail-closed",
        ),
    ],
)
def test_ci_gate_evaluator(
    needs: dict[str, dict[str, object]],
    allow_skipped: set[str],
    expected_failed: list[str],
) -> None:
    gate_mod = _load_module("ci_gate", REPO_ROOT / "ci" / "scripts" / "ci_gate.py")
    assert gate_mod.evaluate_needs(needs, allow_skipped=allow_skipped) == expected_failed
