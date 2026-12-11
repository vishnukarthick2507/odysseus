"""Owner-scoped persistence for the Odysseus Software Development Factory.

This module stores factory metadata only. It never opens project workspaces,
runs commands, or grants an agent filesystem access.
"""
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from src.constants import DATA_DIR

DB_PATH = Path(DATA_DIR) / "factory.db"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_PROJECT_STATES = {"active", "paused", "archived"}
_TASK_STATES = {"backlog", "planned", "in_progress", "blocked", "review", "done", "cancelled"}


@contextmanager
def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize():
    with _connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS factory_projects (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, slug TEXT NOT NULL,
            name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active', workspace_path TEXT,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            UNIQUE(owner, slug)
        );
        CREATE INDEX IF NOT EXISTS ix_factory_projects_owner
            ON factory_projects(owner, updated_at);
        CREATE TABLE IF NOT EXISTS factory_tasks (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES factory_projects(id) ON DELETE CASCADE,
            title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'backlog', priority INTEGER NOT NULL DEFAULT 3,
            assigned_role TEXT, created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS ix_factory_tasks_project
            ON factory_tasks(owner, project_id, status, created_at);
        CREATE TABLE IF NOT EXISTS factory_memory (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL,
            project_id TEXT NOT NULL REFERENCES factory_projects(id) ON DELETE CASCADE,
            category TEXT NOT NULL DEFAULT 'note', content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS ix_factory_memory_project
            ON factory_memory(owner, project_id, created_at);
        CREATE TABLE IF NOT EXISTS factory_events (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL,
            project_id TEXT NOT NULL,
            event_type TEXT NOT NULL, summary TEXT NOT NULL,
            details_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS ix_factory_events_project
            ON factory_events(owner, project_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS factory_approvals (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT NOT NULL,
            title TEXT NOT NULL, request_type TEXT NOT NULL, description TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            requested_by TEXT NOT NULL, reviewed_by TEXT,
            review_note TEXT,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            reviewed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_factory_approvals_project
            ON factory_approvals(owner, project_id, status, created_at DESC);

        CREATE TABLE IF NOT EXISTS factory_runs (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT NOT NULL,
            title TEXT NOT NULL, objective TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'planned',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), finished_at TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_factory_runs_project ON factory_runs(owner,project_id,created_at DESC);
        CREATE TABLE IF NOT EXISTS factory_run_steps (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT NOT NULL, run_id TEXT NOT NULL,
            step_order INTEGER NOT NULL, role TEXT NOT NULL, title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
            output_summary TEXT NOT NULL DEFAULT '', error_summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            UNIQUE(run_id,step_order)
        );
        CREATE INDEX IF NOT EXISTS ix_factory_run_steps ON factory_run_steps(owner,run_id,step_order);
        CREATE TABLE IF NOT EXISTS factory_run_logs (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT NOT NULL, run_id TEXT NOT NULL,
            step_id TEXT, level TEXT NOT NULL, message TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        );
        CREATE INDEX IF NOT EXISTS ix_factory_run_logs ON factory_run_logs(owner,run_id,created_at DESC);
        """)


def _dict(row):
    return dict(row) if row else None


def list_projects(owner: str):
    initialize()
    with _connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM factory_projects WHERE owner=? ORDER BY updated_at DESC", (owner,)
        ).fetchall()]


def create_project(owner: str, name: str, slug: str, description: str = ""):
    initialize()
    name = name.strip()
    if not name:
        raise ValueError("Project name cannot be empty.")
    slug = slug.strip().lower()
    if not _SLUG.fullmatch(slug):
        raise ValueError("Project slug must be 2-63 lowercase letters, numbers, or hyphens.")
    project_id = str(uuid.uuid4())
    with _connect() as db:
        db.execute(
            "INSERT INTO factory_projects(id,owner,slug,name,description) VALUES(?,?,?,?,?)",
            (project_id, owner, slug, name.strip(), description.strip()),
        )
        return _dict(db.execute("SELECT * FROM factory_projects WHERE id=?", (project_id,)).fetchone())


def get_project(owner: str, project_id: str):
    initialize()
    with _connect() as db:
        return _dict(db.execute(
            "SELECT * FROM factory_projects WHERE owner=? AND id=?", (owner, project_id)
        ).fetchone())


def update_project(owner: str, project_id: str, fields: dict):
    allowed = {"name", "description", "status"}
    changes = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if "status" in changes and changes["status"] not in _PROJECT_STATES:
        raise ValueError("Invalid project status.")
    if "name" in changes:
        changes["name"] = changes["name"].strip()
        if not changes["name"]:
            raise ValueError("Project name cannot be empty.")
    if not changes:
        return get_project(owner, project_id)
    changes["updated_at"] = datetime.now(timezone.utc).isoformat()
    initialize()
    with _connect() as db:
        assignments = ", ".join(f"{key}=?" for key in changes)
        db.execute(
            f"UPDATE factory_projects SET {assignments} WHERE owner=? AND id=?",
            (*changes.values(), owner, project_id),
        )
        return _dict(db.execute(
            "SELECT * FROM factory_projects WHERE owner=? AND id=?", (owner, project_id)
        ).fetchone())


def delete_project(owner: str, project_id: str):
    initialize()
    with _connect() as db:
        cur = db.execute("DELETE FROM factory_projects WHERE owner=? AND id=?", (owner, project_id))
        return cur.rowcount == 1



def set_workspace_path(owner: str, project_id: str, workspace_path: str):
    """Register a canonical managed workspace path for an owned project."""
    initialize()
    with _connect() as db:
        db.execute(
            "UPDATE factory_projects SET workspace_path=?, updated_at=? WHERE owner=? AND id=?",
            (workspace_path, datetime.now(timezone.utc).isoformat(), owner, project_id),
        )
        return _dict(db.execute(
            "SELECT * FROM factory_projects WHERE owner=? AND id=?", (owner, project_id)
        ).fetchone())


def list_tasks(owner: str, project_id: str):
    initialize()
    with _connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM factory_tasks WHERE owner=? AND project_id=? ORDER BY priority, created_at",
            (owner, project_id),
        ).fetchall()]


def create_task(owner: str, project_id: str, title: str, description: str = "",
                priority: int = 3, assigned_role: Optional[str] = None):
    initialize()
    title = title.strip()
    if not title:
        raise ValueError("Task title cannot be empty.")
    if not get_project(owner, project_id):
        return None
    if not 1 <= priority <= 5:
        raise ValueError("Priority must be between 1 and 5.")
    task_id = str(uuid.uuid4())
    with _connect() as db:
        db.execute(
            """INSERT INTO factory_tasks(id,owner,project_id,title,description,priority,assigned_role)
               VALUES(?,?,?,?,?,?,?)""",
            (task_id, owner, project_id, title.strip(), description.strip(), priority, assigned_role),
        )
        return _dict(db.execute("SELECT * FROM factory_tasks WHERE id=?", (task_id,)).fetchone())


def update_task(owner: str, task_id: str, fields: dict):
    allowed = {"title", "description", "status", "priority", "assigned_role"}
    changes = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if "status" in changes and changes["status"] not in _TASK_STATES:
        raise ValueError("Invalid task status.")
    if "priority" in changes and not 1 <= changes["priority"] <= 5:
        raise ValueError("Priority must be between 1 and 5.")
    if "title" in changes:
        changes["title"] = changes["title"].strip()
        if not changes["title"]:
            raise ValueError("Task title cannot be empty.")
    if not changes:
        initialize()
        with _connect() as db:
            return _dict(db.execute("SELECT * FROM factory_tasks WHERE owner=? AND id=?",
                                    (owner, task_id)).fetchone())
    changes["updated_at"] = datetime.now(timezone.utc).isoformat()
    initialize()
    with _connect() as db:
        assignments = ", ".join(f"{key}=?" for key in changes)
        db.execute(f"UPDATE factory_tasks SET {assignments} WHERE owner=? AND id=?",
                   (*changes.values(), owner, task_id))
        return _dict(db.execute("SELECT * FROM factory_tasks WHERE owner=? AND id=?",
                                (owner, task_id)).fetchone())


def add_memory(owner: str, project_id: str, content: str, category: str = "note"):
    content = content.strip()
    if not content:
        raise ValueError("Memory content cannot be empty.")
    initialize()
    if not get_project(owner, project_id):
        return None
    memory_id = str(uuid.uuid4())
    with _connect() as db:
        db.execute("INSERT INTO factory_memory(id,owner,project_id,category,content) VALUES(?,?,?,?,?)",
                   (memory_id, owner, project_id, category.strip() or "note", content.strip()))
        return _dict(db.execute("SELECT * FROM factory_memory WHERE id=?", (memory_id,)).fetchone())


def list_memory(owner: str, project_id: str):
    initialize()
    with _connect() as db:
        return [dict(r) for r in db.execute(
            "SELECT * FROM factory_memory WHERE owner=? AND project_id=? ORDER BY created_at DESC",
            (owner, project_id),
        ).fetchall()]


def record_event(owner: str, project_id: str, event_type: str, summary: str, details: Optional[dict] = None):
    """Append an owner-scoped audit event for a project."""
    if not event_type.strip() or not summary.strip():
        raise ValueError("Event type and summary cannot be empty.")
    initialize()
    if not get_project(owner, project_id):
        return None
    event_id = str(uuid.uuid4())
    with _connect() as db:
        db.execute(
            """INSERT INTO factory_events(id,owner,project_id,event_type,summary,details_json)
               VALUES(?,?,?,?,?,?)""",
            (event_id, owner, project_id, event_type.strip()[:80], summary.strip()[:500],
             json.dumps(details or {}, ensure_ascii=False, separators=(",", ":"))),
        )
        return _dict(db.execute("SELECT * FROM factory_events WHERE id=?", (event_id,)).fetchone())


def list_events(owner: str, project_id: str, limit: int = 50):
    """Return recent audit events, never crossing owner or project boundaries."""
    initialize()
    limit = max(1, min(int(limit), 100))
    with _connect() as db:
        rows = db.execute(
            """SELECT * FROM factory_events WHERE owner=? AND project_id=?
               ORDER BY created_at DESC, rowid DESC LIMIT ?""",
            (owner, project_id, limit),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["details"] = json.loads(item.pop("details_json"))
        except (TypeError, ValueError):
            item["details"] = {}
            item.pop("details_json", None)
        result.append(item)
    return result


_APPROVAL_TYPES = {"plan_review", "file_change", "workspace_access", "dependency_change",
                   "test_execution", "deployment", "other"}
_APPROVAL_STATES = {"pending", "approved", "rejected", "cancelled"}


def create_approval(owner: str, project_id: str, title: str, request_type: str,
                    description: str, requested_by: str):
    """Create a review request. It is a record only and never dispatches work."""
    title = title.strip()
    description = description.strip()
    request_type = request_type.strip()
    if not title or not description:
        raise ValueError("Approval title and description cannot be empty.")
    if request_type not in _APPROVAL_TYPES:
        raise ValueError("Invalid approval request type.")
    if not get_project(owner, project_id):
        return None
    approval_id = str(uuid.uuid4())
    with _connect() as db:
        db.execute(
            """INSERT INTO factory_approvals
               (id,owner,project_id,title,request_type,description,requested_by)
               VALUES(?,?,?,?,?,?,?)""",
            (approval_id, owner, project_id, title[:160], request_type,
             description[:8000], requested_by[:120]),
        )
        return _dict(db.execute("SELECT * FROM factory_approvals WHERE id=?",
                                (approval_id,)).fetchone())


def list_approvals(owner: str, project_id: str, limit: int = 50):
    initialize()
    limit = max(1, min(int(limit), 100))
    with _connect() as db:
        return [dict(row) for row in db.execute(
            """SELECT * FROM factory_approvals WHERE owner=? AND project_id=?
               ORDER BY created_at DESC, rowid DESC LIMIT ?""",
            (owner, project_id, limit),
        ).fetchall()]


def decide_approval(owner: str, approval_id: str, reviewer: str,
                    decision: str, review_note: str = ""):
    """One-way decision from pending; decisions cannot be edited or replayed."""
    if decision not in {"approved", "rejected"}:
        raise ValueError("Decision must be approved or rejected.")
    initialize()
    with _connect() as db:
        row = db.execute(
            "SELECT * FROM factory_approvals WHERE owner=? AND id=?",
            (owner, approval_id),
        ).fetchone()
        if not row:
            return None
        if row["status"] != "pending":
            raise ValueError("This approval request has already been decided.")
        now = datetime.now(timezone.utc).isoformat()
        db.execute(
            """UPDATE factory_approvals SET status=?, reviewed_by=?, review_note=?, reviewed_at=?
               WHERE owner=? AND id=? AND status='pending'""",
            (decision, reviewer[:120], review_note.strip()[:2000], now, owner, approval_id),
        )
        return _dict(db.execute(
            "SELECT * FROM factory_approvals WHERE owner=? AND id=?",
            (owner, approval_id),
        ).fetchone())

_RUN_STEP_STATES = {"pending", "in_progress", "completed", "failed", "skipped"}


def create_run(owner, project_id, title, objective, steps):
    title, objective = title.strip(), objective.strip()
    if not title or not objective: raise ValueError("Run title and objective cannot be empty.")
    if not isinstance(steps,list) or not 1 <= len(steps) <= 30: raise ValueError("A run must contain 1-30 steps.")
    if not get_project(owner,project_id): return None
    prepared=[]
    for i,step in enumerate(steps):
        name=str(step.get("title","")).strip()
        if not name: raise ValueError("Run step titles cannot be empty.")
        prepared.append((str(uuid.uuid4()),i,str(step.get("role","Factory")).strip()[:80] or "Factory",
                         name[:200],str(step.get("description","")).strip()[:2000]))
    rid=str(uuid.uuid4()); initialize()
    with _connect() as db:
        db.execute("INSERT INTO factory_runs(id,owner,project_id,title,objective) VALUES(?,?,?,?,?)",
                   (rid,owner,project_id,title[:160],objective[:8000]))
        db.executemany("INSERT INTO factory_run_steps(id,owner,project_id,run_id,step_order,role,title,description) VALUES(?,?,?,?,?,?,?,?)",
                       [(sid,owner,project_id,rid,i,role,name,desc) for sid,i,role,name,desc in prepared])
        db.execute("INSERT INTO factory_run_logs(id,owner,project_id,run_id,level,message) VALUES(?,?,?,?,?,?)",
                   (str(uuid.uuid4()),owner,project_id,rid,"info","Plan created; no agent or command executed."))
    return get_run(owner,rid)


def get_run(owner, run_id):
    initialize()
    with _connect() as db:
        run=_dict(db.execute("SELECT * FROM factory_runs WHERE owner=? AND id=?",(owner,run_id)).fetchone())
        if not run: return None
        run["steps"]=[dict(x) for x in db.execute("SELECT * FROM factory_run_steps WHERE owner=? AND run_id=? ORDER BY step_order",(owner,run_id)).fetchall()]
        run["logs"]=[dict(x) for x in db.execute("SELECT * FROM factory_run_logs WHERE owner=? AND run_id=? ORDER BY created_at DESC,rowid DESC LIMIT 100",(owner,run_id)).fetchall()]
        return run


def list_runs(owner,project_id,limit=25):
    initialize(); limit=max(1,min(int(limit),100))
    with _connect() as db:
        ids=db.execute("SELECT id FROM factory_runs WHERE owner=? AND project_id=? ORDER BY created_at DESC,rowid DESC LIMIT ?",(owner,project_id,limit)).fetchall()
    return [get_run(owner,x["id"]) for x in ids]


def update_run_step(owner,run_id,step_id,status,output_summary="",error_summary=""):
    if status not in _RUN_STEP_STATES: raise ValueError("Invalid run step status.")
    initialize()
    with _connect() as db:
        run=db.execute("SELECT * FROM factory_runs WHERE owner=? AND id=?",(owner,run_id)).fetchone()
        step=db.execute("SELECT * FROM factory_run_steps WHERE owner=? AND run_id=? AND id=?",(owner,run_id,step_id)).fetchone()
        if not run or not step: return None
        if run["status"] in {"completed","failed","cancelled"}: raise ValueError("Run is already closed.")
        now=datetime.now(timezone.utc).isoformat()
        db.execute("UPDATE factory_run_steps SET status=?,output_summary=?,error_summary=?,updated_at=? WHERE owner=? AND run_id=? AND id=?",
                   (status,output_summary.strip()[:4000],error_summary.strip()[:4000],now,owner,run_id,step_id))
        states=[x["status"] for x in db.execute("SELECT status FROM factory_run_steps WHERE owner=? AND run_id=?",(owner,run_id)).fetchall()]
        rs="completed" if all(x in {"completed","skipped"} for x in states) else "failed" if "failed" in states else "in_progress" if "in_progress" in states else "planned"
        db.execute("UPDATE factory_runs SET status=?,updated_at=?,finished_at=? WHERE owner=? AND id=?",(rs,now,now if rs in {"completed","failed"} else None,owner,run_id))
        db.execute("INSERT INTO factory_run_logs(id,owner,project_id,run_id,step_id,level,message) VALUES(?,?,?,?,?,?,?)",
                   (str(uuid.uuid4()),owner,run["project_id"],run_id,step_id,"error" if status=="failed" else "info","Step status recorded: "+status))
    return get_run(owner,run_id)


def cancel_run(owner,run_id):
    initialize()
    with _connect() as db:
        run=db.execute("SELECT * FROM factory_runs WHERE owner=? AND id=?",(owner,run_id)).fetchone()
        if not run: return None
        if run["status"] in {"completed","failed","cancelled"}: raise ValueError("Run is already closed.")
        now=datetime.now(timezone.utc).isoformat()
        db.execute("UPDATE factory_runs SET status='cancelled',updated_at=?,finished_at=? WHERE owner=? AND id=?",(now,now,owner,run_id))
        db.execute("UPDATE factory_run_steps SET status='skipped',updated_at=? WHERE owner=? AND run_id=? AND status IN ('pending','in_progress')",(now,owner,run_id))
        db.execute("INSERT INTO factory_run_logs(id,owner,project_id,run_id,level,message) VALUES(?,?,?,?,?,?)",
                   (str(uuid.uuid4()),owner,run["project_id"],run_id,"warning","Tracker cancelled; no process was stopped because execution is not attached."))
    return get_run(owner,run_id)
