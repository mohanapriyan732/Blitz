"""Shared helpers for workflow tests."""

from app.db import Database
from app.repositories import tool_permissions, workflow_executions, workflows
from app.tools.base import ToolPermissionDecision
from app.tools.gateway import ToolGateway
from app.tools.hashing import argument_hash
from app.tools.registry import ToolRegistry
from app.workflows.worker import WorkflowWorker


def step_spec(
    sequence: int,
    tool_id: str = "system.get_current_time",
    arguments: dict | None = None,
    depends_on: list[int] | None = None,
    requires_approval: bool = False,
    max_attempts: int = 3,
) -> dict:
    arguments = arguments or {}
    return {
        "sequence_number": sequence,
        "tool_id": tool_id,
        "tool_version": "1.0.0",
        "arguments": arguments,
        "argument_hash": argument_hash(arguments),
        "depends_on": depends_on or [],
        "requires_approval": requires_approval,
        "max_attempts": max_attempts,
    }


async def seed_workflow(db: Database, user_id, steps: list[dict], *, title="Test workflow"):
    async with db.transaction() as conn:
        return await workflows.create_with_steps(
            conn,
            user_id,
            title=title,
            description="",
            plan={"goal": title, "steps": []},
            steps=steps,
        )


async def start_execution(db: Database, user_id, workflow_id):
    async with db.transaction() as conn:
        execution = await workflow_executions.create(conn, user_id, workflow_id)
        await workflows.set_status(conn, user_id, workflow_id, "running")
    return execution


async def grant(
    db: Database,
    user_id,
    tool_id: str,
    decision: ToolPermissionDecision = ToolPermissionDecision.ALLOWED,
) -> None:
    async with db.connection() as conn:
        await tool_permissions.upsert(conn, user_id, tool_id, decision)


def make_worker(db: Database, settings, *pairs) -> WorkflowWorker:
    registry = ToolRegistry()
    for definition, executor in pairs:
        registry.register(definition, executor)
    gateway = ToolGateway(registry=registry, db=db, settings=settings)
    return WorkflowWorker(db=db, gateway=gateway, registry=registry, settings=settings)


def make_default_worker(db: Database, settings) -> WorkflowWorker:
    from app.tools.catalog import build_default_registry

    registry = build_default_registry()
    gateway = ToolGateway(registry=registry, db=db, settings=settings)
    return WorkflowWorker(db=db, gateway=gateway, registry=registry, settings=settings)
