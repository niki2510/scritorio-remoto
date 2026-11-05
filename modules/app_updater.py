"""Consulta y aplica actualizaciones de la aplicación desde GitHub."""
import os
import subprocess
import sys


class UpdateError(RuntimeError):
    pass


def _git(root, *args, timeout=60):
    try:
        result = subprocess.run(
            ["git", "-C", root, *args], capture_output=True, text=True,
            timeout=timeout, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UpdateError(f"No se pudo ejecutar Git: {exc}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise UpdateError(detail or "Git devolvió un error.")
    return result.stdout.strip()


def get_status(root, fetch=False):
    root = os.path.abspath(root)
    if not os.path.isdir(os.path.join(root, ".git")):
        raise UpdateError("Esta instalación no procede de un repositorio Git.")

    branch = _git(root, "branch", "--show-current")
    if not branch:
        raise UpdateError("No se puede actualizar con Git en estado detached HEAD.")
    if fetch:
        _git(root, "fetch", "--quiet", "origin", branch, timeout=120)

    commit = _git(root, "rev-parse", "--short=7", "HEAD")
    date = _git(root, "show", "-s", "--format=%cs", "HEAD")
    remote_ref = f"origin/{branch}"
    try:
        counts = _git(root, "rev-list", "--left-right", "--count", f"HEAD...{remote_ref}")
        ahead, behind = (int(value) for value in counts.split())
        remote_commit = _git(root, "rev-parse", "--short=7", remote_ref)
    except (UpdateError, ValueError):
        ahead = behind = 0
        remote_commit = None

    return {
        "branch": branch,
        "commit": commit,
        "date": date,
        "remote_commit": remote_commit,
        "ahead": ahead,
        "behind": behind,
        "update_available": behind > 0,
        "dirty": bool(_git(root, "status", "--porcelain")),
    }


def apply_update(root):
    status = get_status(root, fetch=True)
    if status["dirty"]:
        raise UpdateError("Hay cambios locales sin guardar. Guárdalos antes de actualizar.")
    if status["ahead"]:
        raise UpdateError("La instalación contiene commits locales y no puede actualizarse automáticamente.")
    if not status["update_available"]:
        return status

    old_commit = _git(root, "rev-parse", "HEAD")
    _git(root, "merge", "--ff-only", f"origin/{status['branch']}", timeout=180)
    new_commit = _git(root, "rev-parse", "HEAD")
    changed = _git(root, "diff", "--name-only", old_commit, new_commit).splitlines()
    if "requirements.txt" in changed:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", os.path.join(root, "requirements.txt")],
            capture_output=True, text=True, timeout=600, check=False,
        )
        if result.returncode:
            raise UpdateError("El código se actualizó, pero no se pudieron instalar sus dependencias.")
    return get_status(root)
