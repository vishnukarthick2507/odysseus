# Odysseus Software Development Factory

This is an incremental, local-first project-management layer built into Odysseus. It is intentionally separate from the existing agent execution and workspace systems.

## Current foundation

- Owner-scoped project records, tasks, and project memory are stored in \`DATA_DIR/factory.db\`.
- Project slugs are unique per owner. Deleting a project cascades its tasks and memory.
- The authenticated API is mounted at \`/api/factory\`.
- Factory routes are restricted to administrators (or the explicitly configured single-user mode), using the existing Odysseus security policy.
- The status endpoint explicitly reports \`execution_enabled: false\`.
- Projects can provision an empty, owner-isolated workspace under \`DATA_DIR/factory_workspaces\`; the canonical path is registered against the project.
- Workspace creation rejects symlinked roots and verifies resolved paths remain inside the managed directory. Provisioning does not grant agent access or execute code.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | \`/api/factory/status\` | Feature and execution status |
| GET, POST | \`/api/factory/projects\` | List or create projects |
| GET, PATCH, DELETE | \`/api/factory/projects/{project_id}\` | Read, update, or delete a project |
| GET, POST | \`/api/factory/projects/{project_id}/tasks\` | List or create project tasks |
| PATCH | \`/api/factory/tasks/{task_id}\` | Update a task |
| GET, POST | \`/api/factory/projects/{project_id}/memory\` | Read or add project memory |
| POST | \`/api/factory/projects/{project_id}/workspace\` | Provision an empty managed workspace |
| GET | \`/api/factory/projects/{project_id}/workspace\` | Inspect workspace registration |

Task states: \`backlog\`, \`planned\`, \`in_progress\`, \`blocked\`, \`review\`, \`done\`, \`cancelled\`.

Project states: \`active\`, \`paused\`, \`archived\`.

## Run manager

- Projects can hold ordered run plans with a bounded list of specialist steps.
- Run progress, step outcomes, summaries and a bounded activity log are persisted in the factory database.
- Runs are trackers only: creating, updating or cancelling a run never invokes an agent, starts a process, changes workspace files or grants access.
- Approval decisions remain review records; they do not authorize execution.

Run states: `planned`, `in_progress`, `completed`, `failed`, `cancelled`.
Step states: `pending`, `in_progress`, `completed`, `failed`, `skipped`.

| Method | Path | Purpose |
|---|---|---|
| GET, POST | `/api/factory/projects/{project_id}/runs` | List or create run plans |
| GET | `/api/factory/runs/{run_id}` | Read a run and its steps/logs |
| PATCH | `/api/factory/runs/{run_id}/steps/{step_id}` | Record step progress |
| POST | `/api/factory/runs/{run_id}/cancel` | Close a run tracker |

## Safety boundary

Workspace provisioning creates only an empty directory under the application-managed root. This foundation does **not** mount workspaces into agents, run shell/Python commands, invoke agents, or enable autonomous code changes. Agent access and execution must be added only after a separately reviewed approval model and enforcing containment boundary are implemented and tested. Do not weaken Odysseus containment to make factory execution appear functional.

## Next implementation stages

1. Bind managed workspaces to an explicitly isolated, tested execution boundary; retain fail-closed enforcement.
2. Immutable run records and explicit, separately scoped execution grants. Approval records currently do not authorize execution.
3. Specialist role orchestration using the existing agent runtime, initially sequential on CPU-only hardware.
4. Approval-gated plan/code/test/review cycles.
5. Windows desktop packaging after the web control plane stabilizes.
