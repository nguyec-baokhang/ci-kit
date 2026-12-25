"""Unit tests for `.githooks/pre-commit` secret scanning and SHA-256 verification."""

import hashlib
import os
import platform
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HOOK_PATH = REPO_ROOT / ".githooks" / "pre-commit"


def _make_fake_gitleaks_tarball(
    dest_dir: Path, asset_name: str, script_body: str
) -> tuple[Path, str]:
    bin_path = dest_dir / "gitleaks"
    bin_path.write_text(script_body, encoding="utf-8")
    bin_path.chmod(0o755)

    tar_path = dest_dir / asset_name
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(bin_path, arcname="gitleaks")
    bin_path.unlink()

    sha = hashlib.sha256(tar_path.read_bytes()).hexdigest()
    return tar_path, sha


def _init_temp_git_repo(repo_dir: Path) -> None:
    repo_dir.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "-C", str(repo_dir), "init", "-b", "main"], env=env, check=True)
    (repo_dir / "hello.txt").write_text("clean content\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo_dir), "add", "hello.txt"], env=env, check=True)


def _patched_hook(tmp_path: Path, fake_sha: str) -> Path:
    hook_copy = tmp_path / "pre-commit"
    raw = HOOK_PATH.read_text(encoding="utf-8")
    arch = platform.machine()
    var_name = "GITLEAKS_DARWIN_ARM64_SHA256" if arch == "arm64" else "GITLEAKS_DARWIN_X64_SHA256"
    patched_lines = []
    for line in raw.splitlines():
        if line.startswith(f"{var_name}="):
            patched_lines.append(f'{var_name}="{fake_sha}"')
        else:
            patched_lines.append(line)
    hook_copy.write_text("\n".join(patched_lines) + "\n", encoding="utf-8")
    hook_copy.chmod(0o755)
    return hook_copy


@pytest.mark.unit
@pytest.mark.skipif(platform.system() != "Darwin", reason="Hook currently targets macOS.")
def test_pre_commit_hook_blocks_secret_without_leaking_value(tmp_path: Path) -> None:
    arch_tag = "arm64" if platform.machine() == "arm64" else "x64"
    asset = f"gitleaks_8.30.1_darwin_{arch_tag}.tar.gz"
    serve_dir = tmp_path / "serve"
    serve_dir.mkdir()

    fake_script = """#!/usr/bin/env bash
report=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--report-path" ]; then
    report="$2"
    shift 2
  else
    shift
  fi
done
cat >"$report" <<'JSON'
[{"RuleID":"generic-api-key","File":"hello.txt","StartLine":1,"Secret":"SUPER_SECRET_VALUE_12345"}]
JSON
exit 1
"""
    _, sha = _make_fake_gitleaks_tarball(serve_dir, asset, fake_script)
    hook = _patched_hook(tmp_path, sha)
    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)

    proc = subprocess.run(
        ["bash", str(hook)],
        cwd=repo,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "CI_KIT_CACHE_DIR": str(tmp_path / "cache"),
            "CI_KIT_GITLEAKS_URL": f"file://{serve_dir}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "RuleID=generic-api-key File=hello.txt Line=1" in proc.stderr
    assert "SUPER_SECRET_VALUE_12345" not in proc.stderr
    assert "SUPER_SECRET_VALUE_12345" not in proc.stdout


@pytest.mark.unit
@pytest.mark.skipif(platform.system() != "Darwin", reason="Hook currently targets macOS.")
def test_pre_commit_hook_refuses_sha256_mismatch(tmp_path: Path) -> None:
    arch_tag = "arm64" if platform.machine() == "arm64" else "x64"
    asset = f"gitleaks_8.30.1_darwin_{arch_tag}.tar.gz"
    serve_dir = tmp_path / "serve"
    serve_dir.mkdir()

    _make_fake_gitleaks_tarball(serve_dir, asset, "#!/usr/bin/env bash\nexit 0\n")
    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)

    # Use real HOOK_PATH with real pinned SHA-256 against fake tarball -> must fail closed!
    proc = subprocess.run(
        ["bash", str(HOOK_PATH)],
        cwd=repo,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "CI_KIT_CACHE_DIR": str(tmp_path / "cache"),
            "CI_KIT_GITLEAKS_URL": f"file://{serve_dir}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "SHA-256 verification" in proc.stderr


@pytest.mark.unit
@pytest.mark.skipif(platform.system() != "Darwin", reason="Hook currently targets macOS.")
def test_pre_commit_hook_allows_clean_staged_changes(tmp_path: Path) -> None:
    arch_tag = "arm64" if platform.machine() == "arm64" else "x64"
    asset = f"gitleaks_8.30.1_darwin_{arch_tag}.tar.gz"
    serve_dir = tmp_path / "serve"
    serve_dir.mkdir()

    _, sha = _make_fake_gitleaks_tarball(serve_dir, asset, "#!/usr/bin/env bash\nexit 0\n")
    hook = _patched_hook(tmp_path, sha)
    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)

    proc = subprocess.run(
        ["bash", str(hook)],
        cwd=repo,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "CI_KIT_CACHE_DIR": str(tmp_path / "cache"),
            "CI_KIT_GITLEAKS_URL": f"file://{serve_dir}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
