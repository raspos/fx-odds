"""Exercise the actual status shell against a temporary local bare repository."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


def test_status_git_history(tmp_path):
    root = Path(__file__).resolve().parents[1]
    bash = "C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else "bash"
    if not shutil.which(bash):
        pytest.skip("Git Bash is required to exercise the Linux workflow")
    workflow = yaml.safe_load((root / ".github/workflows/daily.yml").read_bytes())
    script = workflow["jobs"]["trace-status"]["steps"][-1]["run"]
    # Run the installed interpreter through a local shim on Windows.
    import sys
    script = script.replace("python py/trace_status.py", f'"{Path(sys.executable).as_posix()}" py/trace_status.py')
    repo = tmp_path / "checkout"
    repo.mkdir()
    (repo / "py").mkdir()
    shutil.copy(root / "py/trace_status.py", repo / "py")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo).strip()

    git("init", "-q", "-b", "main")
    git("init", "-q", "--bare", "../remote.git")
    git("remote", "add", "origin", "../remote.git")
    for i, error in enumerate(["", "TRACE_BLOCKED", ""]):
        temp = tmp_path / f"run{i}"
        release = temp / "release"
        release.mkdir(parents=True)
        (release / "trace.json").write_text(str(i))
        (release / "trace-raw.json").write_text(str(i))
        (release / "trace-status.json").write_text('{"status":"verified","base_date":"2026-12-15"}')
        env = dict(os.environ, RUNNER_TEMP=temp.as_posix(), GITHUB_RUN_ID=str(i), ERROR_CODE=error)
        subprocess.run([bash, "-eo", "pipefail", "-c", script], cwd=repo, check=True, env=env)
        remote = "origin/trace-status"
        assert git("ls-tree", "--name-only", remote).splitlines() == [
            b"status.json", b"trace-raw.json", b"trace.json"]
        assert git("show", remote + ":trace.json") == (b"0" if error else str(i).encode())
        assert git("rev-list", "--count", remote) == str(i + 1).encode()
        assert (b"delayed" if error else b"verified") in git("show", remote + ":status.json")
