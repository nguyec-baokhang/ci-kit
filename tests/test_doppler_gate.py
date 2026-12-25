"""Unit tests for `ci/scripts/doppler_gate.sh` covering trusted-ref and tag-ancestry rules."""

import os
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GATE_SCRIPT = REPO_ROOT / "ci" / "scripts" / "doppler_gate.sh"


def _run_gate(
    tmp_path: Path,
    extra_env: dict[str, str],
) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
    output_file = tmp_path / "github_output.txt"
    output_file.write_text("", encoding="utf-8")

    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GITHUB_OUTPUT": str(output_file),
        "IDENTITY_ID": "00000000-0000-4000-8000-000000000001",
        "TOKEN": "",
        "PROJECT": "ci",
        "CONFIG": "ci",
        "REQUIRED": "false",
        "TRUSTED_ONLY": "true",
        "IS_FORK": "false",
        "EVENT": "push",
        "REF": "refs/heads/main",
        "DEFAULT_BRANCH": "main",
        **extra_env,
    }
    proc = subprocess.run(
        ["bash", str(GATE_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    outputs: dict[str, str] = {}
    for line in output_file.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            key, val = line.split("=", maxsplit=1)
            outputs[key] = val
    return proc, outputs


def _init_git_repo(repo_dir: Path) -> tuple[str, str]:
    """Create a local repo with `origin/main` at commit A and an unmerged commit B."""
    git_env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }

    def _git(*args: str) -> str:
        res = subprocess.run(
            ["git", "-C", str(repo_dir), *args],
            env=git_env,
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()

    repo_dir.mkdir(parents=True, exist_ok=True)
    _git("init", "-b", "main")
    (repo_dir / "file.txt").write_text("main commit\n", encoding="utf-8")
    _git("add", "file.txt")
    _git("commit", "-m", "main commit")
    main_sha = _git("rev-parse", "HEAD")
    _git("update-ref", "refs/remotes/origin/main", main_sha)

    _git("checkout", "-b", "side-branch")
    (repo_dir / "file.txt").write_text("unmerged commit\n", encoding="utf-8")
    _git("add", "file.txt")
    _git("commit", "-m", "side commit")
    side_sha = _git("rev-parse", "HEAD")

    return main_sha, side_sha


@pytest.mark.unit
@pytest.mark.parametrize(
    ("extra_env", "expected_mode", "expected_untrusted_tag"),
    [
        pytest.param({}, "oidc", "false", id="push-main-oidc"),
        pytest.param(
            {"IDENTITY_ID": "", "TOKEN": "dp.st.test"}, "token", "false", id="push-main-token"
        ),
        pytest.param(
            {"IDENTITY_ID": "", "TOKEN": ""}, "none", "false", id="push-main-unconfigured"
        ),
        pytest.param(
            {"EVENT": "schedule", "REF": "refs/heads/anything"}, "oidc", "false", id="schedule"
        ),
        pytest.param(
            {"EVENT": "workflow_dispatch", "REF": "refs/heads/main"},
            "oidc",
            "false",
            id="dispatch-main",
        ),
        pytest.param(
            {"EVENT": "push", "REF": "refs/heads/feature/x"},
            "none",
            "false",
            id="push-feature-refused",
        ),
        pytest.param(
            {"EVENT": "pull_request", "REF": "refs/pull/1/merge"}, "none", "false", id="pr-refused"
        ),
        pytest.param(
            {"EVENT": "pull_request", "IS_FORK": "true", "TRUSTED_ONLY": "false"},
            "none",
            "false",
            id="fork-pr-always-refused",
        ),
        pytest.param(
            {"EVENT": "issue_comment", "REF": "refs/heads/main"},
            "none",
            "false",
            id="unknown-event-refused",
        ),
        pytest.param(
            {"EVENT": "push", "REF": "refs/tags/v1.2"},
            "none",
            "true",
            id="non-semver-tag-refused",
        ),
        pytest.param(
            {"EVENT": "push", "REF": "refs/tags/v1.2.3"},
            "none",
            "true",
            id="tag-without-checkout-fails-closed",
        ),
    ],
)
def test_doppler_gate_decisions(
    tmp_path: Path,
    extra_env: dict[str, str],
    expected_mode: str,
    expected_untrusted_tag: str,
) -> None:
    proc, outputs = _run_gate(tmp_path, extra_env)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert outputs["mode"] == expected_mode
    assert outputs["untrusted-tag"] == expected_untrusted_tag


@pytest.mark.unit
def test_doppler_gate_verifies_tag_ancestry_against_default_branch(tmp_path: Path) -> None:
    repo_dir = tmp_path / "repo"
    main_sha, side_sha = _init_git_repo(repo_dir)

    proc_in, out_in = _run_gate(
        tmp_path,
        {
            "EVENT": "push",
            "REF": "refs/tags/v1.0.0",
            "GITHUB_WORKSPACE": str(repo_dir),
            "GITHUB_SHA": main_sha,
        },
    )
    assert proc_in.returncode == 0, proc_in.stdout + proc_in.stderr
    assert out_in == {"mode": "oidc", "untrusted-tag": "false"}

    proc_out, out_out = _run_gate(
        tmp_path,
        {
            "EVENT": "push",
            "REF": "refs/tags/v1.0.1",
            "GITHUB_WORKSPACE": str(repo_dir),
            "GITHUB_SHA": side_sha,
        },
    )
    assert proc_out.returncode == 0, proc_out.stdout + proc_out.stderr
    assert out_out == {"mode": "none", "untrusted-tag": "true"}


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_env",
    [
        pytest.param({"TRUSTED_ONLY": "maybe"}, id="invalid-trusted-only"),
        pytest.param({"REQUIRED": "yes"}, id="invalid-required"),
        pytest.param({"PROJECT": ""}, id="missing-project"),
        pytest.param({"CONFIG": ""}, id="missing-config"),
        pytest.param(
            {"IDENTITY_ID": "", "TOKEN": "", "REQUIRED": "true"}, id="required-missing-auth"
        ),
    ],
)
def test_doppler_gate_fails_closed_on_invalid_inputs(
    tmp_path: Path,
    bad_env: dict[str, str],
) -> None:
    proc, _ = _run_gate(tmp_path, bad_env)
    assert proc.returncode == 1
