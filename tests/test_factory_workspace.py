from pathlib import Path

import pytest

from src import factory_store, factory_workspace


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")
    monkeypatch.setattr(factory_workspace, "DATA_DIR", str(tmp_path / "data"))


def test_workspace_is_created_inside_managed_root_and_registered(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    project = factory_store.create_project("alice", "School Portal", "school-portal")

    result = factory_workspace.provision_project_workspace("alice", project["id"])

    workspace = Path(result["workspace_path"])
    assert workspace.is_dir()
    assert workspace.parent.parent.name == "factory_workspaces"
    assert result["execution_enabled"] is False
    saved = factory_store.get_project("alice", project["id"])
    assert saved["workspace_path"] == str(workspace)


def test_workspace_provisioning_is_idempotent(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    project = factory_store.create_project("alice", "CRM", "crm")

    first = factory_workspace.provision_project_workspace("alice", project["id"])
    second = factory_workspace.provision_project_workspace("alice", project["id"])

    assert first["workspace_path"] == second["workspace_path"]
    assert second["created"] is False


def test_workspace_paths_are_isolated_by_owner_and_project(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    alice = factory_store.create_project("alice", "CRM", "crm")
    bob = factory_store.create_project("bob", "CRM", "crm")

    a = factory_workspace.provision_project_workspace("alice", alice["id"])
    b = factory_workspace.provision_project_workspace("bob", bob["id"])

    assert a["workspace_path"] != b["workspace_path"]
    assert Path(a["workspace_path"]).is_dir()
    assert Path(b["workspace_path"]).is_dir()


def test_workspace_rejects_symlinked_managed_root(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    project = factory_store.create_project("alice", "CRM", "crm")
    data = tmp_path / "data"
    data.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (data / "factory_workspaces").symlink_to(outside, target_is_directory=True)

    with pytest.raises(factory_workspace.WorkspaceError):
        factory_workspace.provision_project_workspace("alice", project["id"])


def test_workspace_lookup_does_not_expose_other_owners_project(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    project = factory_store.create_project("alice", "CRM", "crm")
    assert factory_workspace.get_project_workspace("bob", project["id"]) is None
