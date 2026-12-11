from src import factory_store


def test_factory_projects_are_owner_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    project = factory_store.create_project("alice", "School Portal", "school-portal")
    assert project["name"] == "School Portal"
    assert factory_store.get_project("alice", project["id"])["id"] == project["id"]
    assert factory_store.get_project("bob", project["id"]) is None
    assert factory_store.list_projects("bob") == []


def test_factory_tasks_and_memory_are_project_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    project = factory_store.create_project("alice", "CRM", "crm")
    task = factory_store.create_task("alice", project["id"], "Create login flow", priority=2)
    memory = factory_store.add_memory("alice", project["id"], "Use email OTP", "decision")

    assert task["status"] == "backlog"
    assert task["priority"] == 2
    assert factory_store.update_task("alice", task["id"], {"status": "in_progress"})["status"] == "in_progress"
    assert factory_store.list_tasks("bob", project["id"]) == []
    assert factory_store.list_memory("bob", project["id"]) == []
    assert factory_store.list_memory("alice", project["id"])[0]["id"] == memory["id"]


def test_factory_project_delete_cascades_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    project = factory_store.create_project("alice", "CRM", "crm")
    task = factory_store.create_task("alice", project["id"], "Create login flow")
    factory_store.add_memory("alice", project["id"], "Use email OTP")

    assert factory_store.delete_project("alice", project["id"]) is True
    assert factory_store.delete_project("alice", project["id"]) is False
    assert factory_store.list_tasks("alice", project["id"]) == []
    assert factory_store.list_memory("alice", project["id"]) == []


def test_factory_rejects_invalid_values(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    import pytest
    with pytest.raises(ValueError):
        factory_store.create_project("alice", "Bad slug", "Bad Slug")
    project = factory_store.create_project("alice", "CRM", "crm")
    with pytest.raises(ValueError):
        factory_store.create_task("alice", project["id"], "   ")
    with pytest.raises(ValueError):
        factory_store.add_memory("alice", project["id"], "   ")


def test_factory_rejects_duplicate_owner_slug_but_allows_other_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    import sqlite3
    import pytest
    factory_store.create_project("alice", "CRM", "crm")
    with pytest.raises(sqlite3.IntegrityError):
        factory_store.create_project("alice", "Another CRM", "crm")

    other = factory_store.create_project("bob", "CRM", "crm")
    assert other["owner"] == "bob"


def test_factory_updates_validate_states_and_preserve_owner_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    import pytest
    project = factory_store.create_project("alice", "CRM", "crm")
    task = factory_store.create_task("alice", project["id"], "Build login")

    with pytest.raises(ValueError):
        factory_store.update_project("alice", project["id"], {"status": "running"})
    with pytest.raises(ValueError):
        factory_store.update_task("alice", task["id"], {"status": "running"})

    assert factory_store.update_task("bob", task["id"], {"status": "done"}) is None
    assert factory_store.get_project("bob", project["id"]) is None
    assert factory_store.update_project("alice", project["id"], {"status": "paused"})["status"] == "paused"


def test_factory_audit_events_are_project_and_owner_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    project = factory_store.create_project("alice", "School Portal", "school-portal")
    event = factory_store.record_event(
        "alice", project["id"], "task.created", "Task created", {"task_id": "task-1"}
    )

    assert event["event_type"] == "task.created"
    assert factory_store.list_events("alice", project["id"])[0]["details"] == {"task_id": "task-1"}
    assert factory_store.list_events("bob", project["id"]) == []
    assert factory_store.list_events("alice", "another-project") == []


def test_factory_audit_events_survive_project_deletion(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    project = factory_store.create_project("alice", "CRM", "crm")
    factory_store.record_event("alice", project["id"], "project.deleted", "Project deleted")

    assert factory_store.delete_project("alice", project["id"])
    events = factory_store.list_events("alice", project["id"])
    assert len(events) == 1
    assert events[0]["summary"] == "Project deleted"


def test_factory_audit_event_limit_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    project = factory_store.create_project("alice", "CRM", "crm")
    for n in range(5):
        factory_store.record_event("alice", project["id"], "test.event", f"Event {n}")

    assert len(factory_store.list_events("alice", project["id"], 2)) == 2
    assert len(factory_store.list_events("alice", project["id"], 0)) == 1


def test_factory_approval_requests_are_owner_scoped_and_one_way(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    project = factory_store.create_project("alice", "School Portal", "school-portal")
    approval = factory_store.create_approval(
        "alice", project["id"], "Review database plan", "plan_review",
        "Review proposed tables and indexes.", "alice"
    )
    assert approval["status"] == "pending"
    assert factory_store.list_approvals("bob", project["id"]) == []
    assert factory_store.decide_approval("bob", approval["id"], "bob", "approved") is None

    decided = factory_store.decide_approval(
        "alice", approval["id"], "alice", "approved", "Reviewed; record only."
    )
    assert decided["status"] == "approved"
    assert decided["reviewed_by"] == "alice"
    assert decided["review_note"] == "Reviewed; record only."
    import pytest
    with pytest.raises(ValueError):
        factory_store.decide_approval("alice", approval["id"], "alice", "rejected")


def test_factory_approval_validation_and_project_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")

    import pytest
    project = factory_store.create_project("alice", "CRM", "crm")
    with pytest.raises(ValueError):
        factory_store.create_approval("alice", project["id"], " ", "other", "Details", "alice")
    with pytest.raises(ValueError):
        factory_store.create_approval("alice", project["id"], "Test", "run_everything", "Details", "alice")
    assert factory_store.create_approval(
        "alice", "missing", "Test", "other", "Details", "alice"
    ) is None


def test_factory_run_plan_progress_and_owner_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")
    project = factory_store.create_project("alice", "School Portal", "school-portal")
    run = factory_store.create_run("alice", project["id"], "MVP build", "Build and verify an MVP", [
        {"role": "Product Manager", "title": "Confirm requirements"},
        {"role": "QA Engineer", "title": "Write acceptance tests"},
    ])
    assert run["status"] == "planned"
    assert len(run["steps"]) == 2
    assert factory_store.get_run("bob", run["id"]) is None
    assert factory_store.list_runs("bob", project["id"]) == []
    updated = factory_store.update_run_step("alice", run["id"], run["steps"][0]["id"], "in_progress")
    assert updated["status"] == "in_progress"
    updated = factory_store.update_run_step("alice", run["id"], run["steps"][0]["id"], "completed", "Requirements approved")
    assert updated["steps"][0]["output_summary"] == "Requirements approved"
    updated = factory_store.update_run_step("alice", run["id"], run["steps"][1]["id"], "completed")
    assert updated["status"] == "completed"
    assert len(updated["logs"]) >= 3


def test_factory_run_validation_and_cancel_are_record_only(tmp_path, monkeypatch):
    import pytest
    monkeypatch.setattr(factory_store, "DB_PATH", tmp_path / "factory.db")
    project = factory_store.create_project("alice", "CRM", "crm")
    with pytest.raises(ValueError):
        factory_store.create_run("alice", project["id"], "Empty", "Objective", [])
    with pytest.raises(ValueError):
        factory_store.create_run("alice", project["id"], "Bad", "Objective", [{"title": " "}])
    run = factory_store.create_run("alice", project["id"], "Review", "Review changes", [{"title": "Inspect diff"}])
    cancelled = factory_store.cancel_run("alice", run["id"])
    assert cancelled["status"] == "cancelled"
    assert cancelled["steps"][0]["status"] == "skipped"
    assert "No process was stopped" in cancelled["logs"][0]["message"]
    with pytest.raises(ValueError):
        factory_store.cancel_run("alice", run["id"])
