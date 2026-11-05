import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules import app_updater  # noqa: E402


def _git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


def test_status_and_fast_forward_update(tmp_path):
    remote = tmp_path / "remote.git"
    source = tmp_path / "source"
    installed = tmp_path / "installed"
    _git(tmp_path, "init", "--bare", str(remote))
    _git(tmp_path, "clone", str(remote), str(source))
    _git(source, "config", "user.email", "test@example.com")
    _git(source, "config", "user.name", "Test")
    (source / "app.txt").write_text("v1")
    _git(source, "add", "app.txt")
    _git(source, "commit", "-m", "v1")
    _git(source, "branch", "-M", "main")
    _git(source, "push", "-u", "origin", "main")
    _git(tmp_path, "clone", "-b", "main", str(remote), str(installed))

    (source / "app.txt").write_text("v2")
    _git(source, "commit", "-am", "v2")
    _git(source, "push")

    status = app_updater.get_status(str(installed), fetch=True)
    assert status["update_available"] is True
    updated = app_updater.apply_update(str(installed))
    assert updated["update_available"] is False
    assert (installed / "app.txt").read_text() == "v2"


def test_update_refuses_dirty_worktree(tmp_path):
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "tracked.txt").write_text("ok")
    _git(tmp_path, "add", "tracked.txt")
    _git(tmp_path, "commit", "-m", "initial")
    _git(tmp_path, "remote", "add", "origin", str(tmp_path))
    (tmp_path / "tracked.txt").write_text("changed")

    try:
        app_updater.apply_update(str(tmp_path))
    except app_updater.UpdateError as exc:
        assert "cambios locales" in str(exc)
    else:
        raise AssertionError("La actualización debía rechazar cambios locales")
