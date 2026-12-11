"""Authenticated API for the Software Development Factory control plane.

Only project/task/memory metadata is exposed here. Workspace execution is not
implemented by this API and remains subject to a separate containment design.
"""
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from src.auth_helpers import get_current_user
from src.tool_security import owner_is_admin_or_single_user
from src import factory_store as store
from src.factory_workspace import WorkspaceError, provision_project_workspace, get_project_workspace


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=2, max_length=63)
    description: str = Field(default="", max_length=4000)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[str] = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=4000)
    priority: int = Field(default=3, ge=1, le=5)
    assigned_role: Optional[str] = Field(default=None, max_length=80)


class TaskUpdate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=240)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[str] = None
    priority: Optional[int] = Field(default=None, ge=1, le=5)
    assigned_role: Optional[str] = Field(default=None, max_length=80)


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=12000)
    category: str = Field(default="note", max_length=60)


class ApprovalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    request_type: str = Field(default="other", max_length=40)
    description: str = Field(min_length=1, max_length=8000)


class ApprovalDecision(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    review_note: str = Field(default="", max_length=2000)



class RunStepInput(BaseModel):
    role: str = Field(default="Factory", max_length=80)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)


class RunCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    objective: str = Field(min_length=1, max_length=8000)
    steps: list[RunStepInput] = Field(min_length=1, max_length=30)


class RunStepUpdate(BaseModel):
    status: str = Field(pattern="^(pending|in_progress|completed|failed|skipped)$")
    output_summary: str = Field(default="", max_length=4000)
    error_summary: str = Field(default="", max_length=4000)

def setup_factory_routes():
    router = APIRouter(prefix="/api/factory", tags=["factory"])

    def _owner(request: Request) -> str:
        owner = get_current_user(request)
        if not owner or not owner_is_admin_or_single_user(owner):
            raise HTTPException(status_code=403, detail="Factory access is admin-only.")
        return owner

    @router.get("/status")
    def status(request: Request):
        _owner(request)
        return {"enabled": True, "execution_enabled": False,
                "capabilities": ["projects", "tasks", "project_memory", "managed_workspaces", "audit_activity", "run_tracking"],
                "next_stage": "isolated_execution_boundary"}

    @router.get("/projects")
    def projects(request: Request):
        return {"projects": store.list_projects(_owner(request))}

    @router.post("/projects", status_code=201)
    def create_project(body: ProjectCreate, request: Request):
        try:
            owner = _owner(request)
            project = store.create_project(owner, body.name, body.slug, body.description)
            store.record_event(owner, project["id"], "project.created", "Project created",
                               {"slug": project["slug"]})
            return project
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise HTTPException(status_code=409, detail="That project slug already exists.")
            raise

    @router.get("/projects/{project_id}")
    def get_project(project_id: str, request: Request):
        project = store.get_project(_owner(request), project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        return project

    @router.patch("/projects/{project_id}")
    def update_project(project_id: str, body: ProjectUpdate, request: Request):
        try:
            project = store.update_project(_owner(request), project_id, body.model_dump(exclude_unset=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")
        store.record_event(_owner(request), project_id, "project.updated", "Project settings updated",
                           {"changed_fields": sorted(body.model_dump(exclude_unset=True).keys())})
        return project

    @router.delete("/projects/{project_id}")
    def delete_project(project_id: str, request: Request):
        owner = _owner(request)
        if not store.get_project(owner, project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        store.record_event(owner, project_id, "project.deleted", "Project deleted")
        if not store.delete_project(owner, project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return {"deleted": True}


    @router.post("/projects/{project_id}/workspace", status_code=201)
    def create_workspace(project_id: str, request: Request):
        owner = _owner(request)
        try:
            result = provision_project_workspace(owner, project_id)
            store.record_event(owner, project_id, "workspace.provisioned",
                               "Managed workspace provisioned",
                               {"created": result.get("created", False)})
            return result
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except WorkspaceError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except OSError:
            raise HTTPException(status_code=500, detail="Workspace directory could not be provisioned safely.")

    @router.get("/projects/{project_id}/workspace")
    def workspace(project_id: str, request: Request):
        try:
            result = get_project_workspace(_owner(request), project_id)
        except WorkspaceError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if result is None:
            raise HTTPException(status_code=404, detail="Project not found.")
        return result

    @router.get("/projects/{project_id}/tasks")
    def tasks(project_id: str, request: Request):
        owner = _owner(request)
        if not store.get_project(owner, project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return {"tasks": store.list_tasks(owner, project_id)}

    @router.post("/projects/{project_id}/tasks", status_code=201)
    def create_task(project_id: str, body: TaskCreate, request: Request):
        try:
            task = store.create_task(_owner(request), project_id, body.title, body.description,
                                     body.priority, body.assigned_role)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not task:
            raise HTTPException(status_code=404, detail="Project not found.")
        store.record_event(_owner(request), project_id, "task.created", "Task created",
                           {"task_id": task["id"], "title": task["title"],
                            "priority": task["priority"]})
        return task

    @router.patch("/tasks/{task_id}")
    def update_task(task_id: str, body: TaskUpdate, request: Request):
        try:
            task = store.update_task(_owner(request), task_id, body.model_dump(exclude_unset=True))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not task:
            raise HTTPException(status_code=404, detail="Task not found.")
        project = store.get_project(_owner(request), task["project_id"])
        if project:
            store.record_event(_owner(request), task["project_id"], "task.updated",
                               "Task updated", {"task_id": task_id,
                               "changed_fields": sorted(body.model_dump(exclude_unset=True).keys())})
        return task

    @router.get("/projects/{project_id}/memory")
    def memory(project_id: str, request: Request):
        owner = _owner(request)
        if not store.get_project(owner, project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return {"items": store.list_memory(owner, project_id)}

    @router.post("/projects/{project_id}/memory", status_code=201)
    def add_memory(project_id: str, body: MemoryCreate, request: Request):
        item = store.add_memory(_owner(request), project_id, body.content, body.category)
        if not item:
            raise HTTPException(status_code=404, detail="Project not found.")
        store.record_event(_owner(request), project_id, "memory.added", "Project memory note added",
                           {"category": item["category"], "memory_id": item["id"]})
        return item

    @router.get("/projects/{project_id}/activity")
    def activity(project_id: str, request: Request, limit: int = 50):
        owner = _owner(request)
        if not store.get_project(owner, project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return {"events": store.list_events(owner, project_id, limit)}


    @router.get("/projects/{project_id}/runs")
    def runs(project_id: str, request: Request, limit: int = 25):
        owner = _owner(request)
        if not store.get_project(owner, project_id): raise HTTPException(status_code=404, detail="Project not found.")
        return {"runs": store.list_runs(owner, project_id, limit)}

    @router.post("/projects/{project_id}/runs", status_code=201)
    def create_run(project_id: str, body: RunCreate, request: Request):
        owner = _owner(request)
        try:
            item = store.create_run(owner, project_id, body.title, body.objective, [x.model_dump() for x in body.steps])
        except ValueError as exc: raise HTTPException(status_code=400, detail=str(exc))
        if not item: raise HTTPException(status_code=404, detail="Project not found.")
        store.record_event(owner, project_id, "run.plan_created", "Run plan created", {"run_id": item["id"], "step_count": len(item["steps"])})
        return item

    @router.get("/runs/{run_id}")
    def get_run(run_id: str, request: Request):
        item=store.get_run(_owner(request),run_id)
        if not item: raise HTTPException(status_code=404,detail="Run not found.")
        return item

    @router.patch("/runs/{run_id}/steps/{step_id}")
    def update_run_step(run_id: str, step_id: str, body: RunStepUpdate, request: Request):
        owner=_owner(request)
        try: item=store.update_run_step(owner,run_id,step_id,body.status,body.output_summary,body.error_summary)
        except ValueError as exc: raise HTTPException(status_code=409,detail=str(exc))
        if not item: raise HTTPException(status_code=404,detail="Run or step not found.")
        store.record_event(owner,item["project_id"],"run.step_updated","Run step status recorded",{"run_id":run_id,"step_id":step_id,"status":body.status})
        return item

    @router.post("/runs/{run_id}/cancel")
    def cancel_run(run_id: str, request: Request):
        owner=_owner(request)
        try: item=store.cancel_run(owner,run_id)
        except ValueError as exc: raise HTTPException(status_code=409,detail=str(exc))
        if not item: raise HTTPException(status_code=404,detail="Run not found.")
        store.record_event(owner,item["project_id"],"run.cancelled","Run tracker cancelled",{"run_id":run_id})
        return item

    @router.get("/projects/{project_id}/approvals")
    def approvals(project_id: str, request: Request, limit: int = 50):
        owner = _owner(request)
        if not store.get_project(owner, project_id):
            raise HTTPException(status_code=404, detail="Project not found.")
        return {"approvals": store.list_approvals(owner, project_id, limit)}

    @router.post("/projects/{project_id}/approvals", status_code=201)
    def create_approval(project_id: str, body: ApprovalCreate, request: Request):
        owner = _owner(request)
        try:
            item = store.create_approval(owner, project_id, body.title, body.request_type,
                                         body.description, owner)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not item:
            raise HTTPException(status_code=404, detail="Project not found.")
        store.record_event(owner, project_id, "approval.requested", "Approval requested",
                           {"approval_id": item["id"], "request_type": item["request_type"]})
        return item

    @router.patch("/approvals/{approval_id}")
    def decide_approval(approval_id: str, body: ApprovalDecision, request: Request):
        owner = _owner(request)
        try:
            item = store.decide_approval(owner, approval_id, owner,
                                         body.decision, body.review_note)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if not item:
            raise HTTPException(status_code=404, detail="Approval request not found.")
        store.record_event(owner, item["project_id"], "approval." + item["status"],
                           "Approval " + item["status"],
                           {"approval_id": item["id"], "review_note": item["review_note"]})
        return item

    return router
