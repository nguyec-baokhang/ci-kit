"""Contract tests enforcing GYST-hardened reusable CI invariants across `.github/workflows/`."""

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest
from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[1]
_SHA_PIN_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*@[0-9a-f]{40}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_EXPR_RE = re.compile(r"\$\{\{.*?\}\}")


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


def _assert_workflow_contracts(root: Path) -> None:
    yaml = YAML(typ="safe")
    wf_files = _load_workflow_files(root)
    assert wf_files, "Expected at least one workflow YAML file."

    for wf_path in wf_files:
        raw_text = wf_path.read_text(encoding="utf-8")
        doc = yaml.load(raw_text)
        assert isinstance(doc, dict), f"{wf_path}: workflow must parse to a dict."
        assert doc.get("permissions") == {}, f"{wf_path}: top-level permissions must be empty {{}}."

        jobs = doc.get("jobs")
        assert isinstance(jobs, dict), f"{wf_path}: jobs must be a mapping."
        assert jobs, f"{wf_path}: workflow must define jobs."

        # Check raw lines for SHA pinning + version comment on every external `uses:`.
        for line_no, line in enumerate(raw_text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped.startswith(("uses:", "- uses:")):
                continue
            rhs = stripped.split("uses:", maxsplit=1)[1].strip()
            if rhs.startswith("./"):
                continue
            assert " # v" in rhs, f"{wf_path}:{line_no}: action missing '# vX.Y.Z' comment."
            ref = rhs.split(" #", maxsplit=1)[0].strip()
            assert _SHA_PIN_RE.match(ref), f"{wf_path}:{line_no}: action not SHA-pinned: {ref}"

        for job_name, job in jobs.items():
            assert isinstance(job, dict)
            assert "permissions" in job, f"{wf_path} ({job_name}): explicit permissions required."
            if "uses" in job:
                continue  # Reusable workflow caller job.
            assert "timeout-minutes" in job, f"{wf_path} ({job_name}): timeout-minutes required."
            steps = job.get("steps")
            assert isinstance(steps, list), f"{wf_path} ({job_name}): steps must be a list."
            assert steps, f"{wf_path} ({job_name}): steps required."

            harden_steps = [
                s
                for s in steps
                if isinstance(s, dict)
                and str(s.get("uses", "")).startswith("step-security/harden-runner@")
            ]
            assert harden_steps, f"{wf_path} ({job_name}): missing step-security/harden-runner."
            assert (harden_steps[0].get("with") or {}).get("disable-sudo") is True, (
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


@pytest.mark.unit
def test_reusable_workflows_are_in_sync_with_ci_toolkit() -> None:
    sync_mod = _load_module("sync_workflows", REPO_ROOT / "ci" / "sync_workflows.py")
    drift = sync_mod.sync_workflows(REPO_ROOT, check_only=True)
    assert drift == [], f"Reusable workflows out of sync: {drift}"


@pytest.mark.unit
def test_pins_json_uses_valid_shas_and_sha256_digests() -> None:
    pins = json.loads((REPO_ROOT / "ci" / "pins.json").read_text(encoding="utf-8"))
    for name, entry in pins["actions"].items():
        assert _SHA_PIN_RE.match(entry["ref"]), f"Invalid action SHA pin for {name}: {entry['ref']}"
        assert entry["version"].startswith("v"), f"Version must start with 'v' for {name}."
    for name, entry in pins["binaries"].items():
        assert _SHA256_RE.match(entry["sha256"]), f"Invalid SHA-256 for binary {name}."
    assert "uv" in pins["binaries"], "uv binary pin must be present for uv audit."


@pytest.mark.unit
def test_all_workflows_satisfy_gyst_hardening_contracts() -> None:
    _assert_workflow_contracts(REPO_ROOT)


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


@pytest.mark.unit
def test_export_standalone_produces_valid_ci_repository(tmp_path: Path) -> None:
    export_mod = _load_module("export_standalone", REPO_ROOT / "ci" / "export_standalone.py")
    dest = tmp_path / "ci-kit"
    export_mod.export_standalone(REPO_ROOT, dest, repo_slug="example/ci-kit")

    sync_mod = _load_module("sync_workflows_export", dest / "ci" / "sync_workflows.py")
    assert sync_mod.sync_workflows(dest, check_only=True) == []
    _assert_workflow_contracts(dest)
    assert (dest / ".github" / "dependabot.yml").is_file()
    assert (dest / "tests" / "test_ci_contracts.py").is_file()
