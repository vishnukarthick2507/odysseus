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

## Safety boundary

Workspace provisioning creates only an empty directory under the application-managed root. This foundation does **not** mount workspaces into agents, run shell/Python commands, invoke agents, or enable autonomous code changes. Those capabilities must be added only after a separately reviewed workspace registry, approval model, and enforcing containment boundary are implemented and tested. Do not weaken Odysseus containment to make factory execution appear functional.

## Next implementation stages

1. Workspace registry with canonical path validation and per-project isolation.
2. Activity/run history and richer project planning in the dashboard.
3. Specialist role orchestration using the existing agent runtime, initially sequential on CPU-only hardware.
4. Approval-gated execution, test/review cycles, and auditable run records.
5. Windows desktop packaging after the web control plane stabilizes.
