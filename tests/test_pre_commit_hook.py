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


def _make_fake_tarball(
    dest_dir: Path, asset_name: str, bin_name: str, script_body: str
) -> tuple[Path, str]:
    bin_path = dest_dir / bin_name
    bin_path.write_text(script_body, encoding="utf-8")
    bin_path.chmod(0o755)

    tar_path = dest_dir / asset_name
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(bin_path, arcname=bin_name)
    bin_path.unlink()

    sha = hashlib.sha256(tar_path.read_bytes()).hexdigest()
    return tar_path, sha


def _make_fake_raw_binary(dest_dir: Path, asset_name: str, script_body: str) -> tuple[Path, str]:
    bin_path = dest_dir / asset_name
    bin_path.write_text(script_body, encoding="utf-8")
    bin_path.chmod(0o755)
    sha = hashlib.sha256(bin_path.read_bytes()).hexdigest()
    return bin_path, sha


def _make_fake_gitleaks_tarball(
    dest_dir: Path, asset_name: str, script_body: str
) -> tuple[Path, str]:
    return _make_fake_tarball(dest_dir, asset_name, "gitleaks", script_body)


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


def _patched_hook(tmp_path: Path, fake_sha: str, extra_shas: dict[str, str] | None = None) -> Path:
    hook_copy = tmp_path / "pre-commit"
    raw = HOOK_PATH.read_text(encoding="utf-8")
    arch = platform.machine()
    suffix = "DARWIN_ARM64_SHA256" if arch == "arm64" else "DARWIN_X64_SHA256"
    replacements = {f"GITLEAKS_{suffix}": fake_sha}
    for prefix, sha in (extra_shas or {}).items():
        replacements[f"{prefix}_{suffix}"] = sha

    patched_lines = []
    for line in raw.splitlines():
        replaced = False
        for var_name, sha in replacements.items():
            if line.startswith(f"{var_name}="):
                patched_lines.append(f'{var_name}="{sha}"')
                replaced = True
                break
        if not replaced:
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


@pytest.mark.unit
@pytest.mark.skipif(platform.system() != "Darwin", reason="Hook currently targets macOS.")
def test_pre_commit_optional_shell_lint_blocks_shfmt_failure(tmp_path: Path) -> None:
    is_arm64 = platform.machine() == "arm64"
    gl_asset = f"gitleaks_8.30.1_darwin_{'arm64' if is_arm64 else 'x64'}.tar.gz"
    sc_asset = f"shellcheck-v0.11.0.darwin.{'aarch64' if is_arm64 else 'x86_64'}.tar.gz"
    sf_asset = f"shfmt_v3.14.1_darwin_{'arm64' if is_arm64 else 'amd64'}"

    serve_dir = tmp_path / "serve"
    serve_dir.mkdir()
    _, gl_sha = _make_fake_gitleaks_tarball(serve_dir, gl_asset, "#!/usr/bin/env bash\nexit 0\n")
    _, sc_sha = _make_fake_tarball(
        serve_dir, sc_asset, "shellcheck", "#!/usr/bin/env bash\nexit 0\n"
    )
    _, sf_sha = _make_fake_raw_binary(
        serve_dir, sf_asset, "#!/usr/bin/env bash\necho 'diff bad.sh'\nexit 1\n"
    )
    hook = _patched_hook(tmp_path, gl_sha, {"SHELLCHECK": sc_sha, "SHFMT": sf_sha})

    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)
    (repo / "script.sh").write_text("#!/usr/bin/env bash\necho hi\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "script.sh"], check=True)

    proc = subprocess.run(
        ["bash", str(hook)],
        cwd=repo,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "CI_KIT_CACHE_DIR": str(tmp_path / "cache"),
            "CI_KIT_PRECOMMIT_LINT": "shell",
            "CI_KIT_GITLEAKS_URL": f"file://{serve_dir}",
            "CI_KIT_SHELLCHECK_URL": f"file://{serve_dir}",
            "CI_KIT_SHFMT_URL": f"file://{serve_dir}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "shfmt formatting diff detected" in proc.stderr


@pytest.mark.unit
@pytest.mark.skipif(platform.system() != "Darwin", reason="Hook currently targets macOS.")
def test_pre_commit_optional_go_lint_blocks_golangci_lint_failure(tmp_path: Path) -> None:
    is_arm64 = platform.machine() == "arm64"
    gl_asset = f"gitleaks_8.30.1_darwin_{'arm64' if is_arm64 else 'x64'}.tar.gz"
    gc_asset = f"golangci-lint-2.16.0-darwin-{'arm64' if is_arm64 else 'amd64'}.tar.gz"

    serve_dir = tmp_path / "serve"
    serve_dir.mkdir()
    _, gl_sha = _make_fake_gitleaks_tarball(serve_dir, gl_asset, "#!/usr/bin/env bash\nexit 0\n")
    _, gc_sha = _make_fake_tarball(
        serve_dir,
        gc_asset,
        "golangci-lint",
        "#!/usr/bin/env bash\necho 'main.go:1:1: lint error'\nexit 1\n",
    )
    hook = _patched_hook(tmp_path, gl_sha, {"GOLANGCI_LINT": gc_sha})

    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)
    mod_dir = repo / "svc"
    mod_dir.mkdir()
    (mod_dir / "go.mod").write_text("module example.com/svc\n\ngo 1.24\n", encoding="utf-8")
    (mod_dir / "main.go").write_text("package main\nfunc main() {}\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "svc/go.mod", "svc/main.go"], check=True)

    proc = subprocess.run(
        ["bash", str(hook)],
        cwd=repo,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "CI_KIT_CACHE_DIR": str(tmp_path / "cache"),
            "CI_KIT_PRECOMMIT_LINT": "go",
            "CI_KIT_GITLEAKS_URL": f"file://{serve_dir}",
            "CI_KIT_GOLANGCI_LINT_URL": f"file://{serve_dir}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "golangci-lint failed in svc" in proc.stderr


@pytest.mark.unit
@pytest.mark.skipif(platform.system() != "Darwin", reason="Hook currently targets macOS.")
def test_pre_commit_optional_python_lint_blocks_ruff_failure(tmp_path: Path) -> None:
    is_arm64 = platform.machine() == "arm64"
    gl_asset = f"gitleaks_8.30.1_darwin_{'arm64' if is_arm64 else 'x64'}.tar.gz"
    rf_asset = f"ruff-{'aarch64' if is_arm64 else 'x86_64'}-apple-darwin.tar.gz"

    serve_dir = tmp_path / "serve"
    serve_dir.mkdir()
    _, gl_sha = _make_fake_gitleaks_tarball(serve_dir, gl_asset, "#!/usr/bin/env bash\nexit 0\n")
    _, rf_sha = _make_fake_tarball(
        serve_dir,
        rf_asset,
        "ruff",
        "#!/usr/bin/env bash\necho 'app.py:1:1: F401 unused import'\nexit 1\n",
    )
    hook = _patched_hook(tmp_path, gl_sha, {"RUFF": rf_sha})

    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)
    (repo / "app.py").write_text("import os\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "app.py"], check=True)

    proc = subprocess.run(
        ["bash", str(hook)],
        cwd=repo,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "CI_KIT_CACHE_DIR": str(tmp_path / "cache"),
            "CI_KIT_PRECOMMIT_LINT": "python",
            "CI_KIT_GITLEAKS_URL": f"file://{serve_dir}",
            "CI_KIT_RUFF_URL": f"file://{serve_dir}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "ruff check failed" in proc.stderr


@pytest.mark.unit
@pytest.mark.skipif(platform.system() != "Darwin", reason="Hook currently targets macOS.")
def test_pre_commit_rejects_unknown_lint_option(tmp_path: Path) -> None:
    is_arm64 = platform.machine() == "arm64"
    gl_asset = f"gitleaks_8.30.1_darwin_{'arm64' if is_arm64 else 'x64'}.tar.gz"
    serve_dir = tmp_path / "serve"
    serve_dir.mkdir()
    _, gl_sha = _make_fake_gitleaks_tarball(serve_dir, gl_asset, "#!/usr/bin/env bash\nexit 0\n")
    hook = _patched_hook(tmp_path, gl_sha)

    repo = tmp_path / "repo"
    _init_temp_git_repo(repo)

    proc = subprocess.run(
        ["bash", str(hook)],
        cwd=repo,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path),
            "CI_KIT_CACHE_DIR": str(tmp_path / "cache"),
            "CI_KIT_PRECOMMIT_LINT": "bogus",
            "CI_KIT_GITLEAKS_URL": f"file://{serve_dir}",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "unknown ci-kit.preCommitLint value" in proc.stderr
