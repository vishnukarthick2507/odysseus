"""Provision isolated, managed directories for Factory projects.

This module only creates empty directories and registers their canonical paths.
It does not mount them into an agent, read/write project files, or execute code.
"""
import hashlib
import os
from pathlib import Path

from src.constants import DATA_DIR
from src import factory_store


class WorkspaceError(ValueError):
    """A managed workspace could not be safely provisioned."""


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def provision_project_workspace(owner: str, project_id: str) -> dict:
    project = factory_store.get_project(owner, project_id)
    if not project:
        raise LookupError("Project not found.")

    data_root = Path(DATA_DIR).expanduser().resolve()
    data_root.mkdir(parents=True, exist_ok=True)
    root_candidate = data_root / "factory_workspaces"
    if root_candidate.is_symlink():
        raise WorkspaceError("The managed workspace root cannot be a symbolic link.")
    root_candidate.mkdir(mode=0o700, exist_ok=True)
    workspace_root = root_candidate.resolve(strict=True)
    if not _inside(workspace_root, data_root):
        raise WorkspaceError("The managed workspace root escapes the application data directory.")

    owner_key = hashlib.sha256(owner.encode("utf-8")).hexdigest()[:24]
    owner_dir = workspace_root / owner_key
    if owner_dir.is_symlink():
        raise WorkspaceError("The owner workspace directory cannot be a symbolic link.")
    owner_dir.mkdir(mode=0o700, exist_ok=True)
    owner_dir = owner_dir.resolve(strict=True)
    if not _inside(owner_dir, workspace_root):
        raise WorkspaceError("The owner workspace directory escapes its managed root.")

    target = owner_dir / project_id
    if target.is_symlink():
        raise WorkspaceError("The project workspace cannot be a symbolic link.")
    target.mkdir(mode=0o700, exist_ok=True)
    canonical = target.resolve(strict=True)
    if not _inside(canonical, owner_dir) or canonical == owner_dir:
        raise WorkspaceError("The project workspace escapes its owner directory.")
    if not canonical.is_dir():
        raise WorkspaceError("The project workspace is not a directory.")

    existing = project.get("workspace_path")
    if existing and Path(existing).resolve() != canonical:
        raise WorkspaceError("A different workspace is already registered for this project.")

    registered = factory_store.set_workspace_path(owner, project_id, str(canonical))
    if not registered:
        raise LookupError("Project not found.")
    return {
        "project_id": project_id,
        "workspace_id": project_id,
        "workspace_path": str(canonical),
        "created": not bool(existing),
        "execution_enabled": False,
        "capabilities": ["directory_created", "path_registered"],
    }


def get_project_workspace(owner: str, project_id: str) -> dict | None:
    project = factory_store.get_project(owner, project_id)
    if not project:
        return None
    path = project.get("workspace_path")
    if not path:
        return {"project_id": project_id, "provisioned": False, "execution_enabled": False}
    canonical = Path(path).resolve(strict=False)
    root = (Path(DATA_DIR).expanduser().resolve() / "factory_workspaces").resolve(strict=False)
    if not _inside(canonical, root):
        raise WorkspaceError("The registered workspace path is outside the managed workspace root.")
    return {
        "project_id": project_id,
        "provisioned": canonical.is_dir(),
        "workspace_id": project_id,
        "workspace_path": str(canonical),
        "execution_enabled": False,
    }
