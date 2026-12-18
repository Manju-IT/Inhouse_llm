"""Repository for :class:`~app.database.models.agent_plan.AgentPlan`."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from .base import BaseRepository
from ..models import AgentPlan, AgentPlanStep


class AgentPlanRepository(BaseRepository[AgentPlan]):
    model = AgentPlan

    async def next_revision(self, task_id: int) -> int:
        stmt = select(func.coalesce(func.max(AgentPlan.revision), 0)).where(
            AgentPlan.task_id == task_id
        )
        result = await self.session.execute(stmt)
        return int(result.scalar_one() or 0) + 1

    async def latest_for_task(self, task_id: int) -> AgentPlan | None:
        stmt = (
            select(AgentPlan).options(selectinload(AgentPlan.steps))
            .where(AgentPlan.task_id == task_id)
            .order_by(AgentPlan.revision.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_revision(self, task_id: int, revision: int) -> AgentPlan | None:
        stmt = select(AgentPlan).options(selectinload(AgentPlan.steps)).where(
            AgentPlan.task_id == task_id, AgentPlan.revision == revision
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_for_task(self, task_id: int) -> list[AgentPlan]:
        stmt = (
            select(AgentPlan).options(selectinload(AgentPlan.steps))
            .where(AgentPlan.task_id == task_id)
            .order_by(AgentPlan.revision.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create_with_steps(
        self,
        *,
        task_id: int,
        revision: int,
        rationale: str,
        missing_information: list[str],
        steps: list[dict],
    ) -> AgentPlan:
        plan = AgentPlan(
            task_id=task_id,
            revision=revision,
            rationale=rationale,
            missing_information=list(missing_information),
        )
        self.session.add(plan)
        await self.session.flush()

        for step in steps:
            self.session.add(
                AgentPlanStep(
                    plan_id=plan.id,
                    step_id=step["step_id"],
                    step_index=step["step_index"],
                    kind=step["kind"],
                    description=step.get("description", ""),
                    tool_id=step.get("tool_id"),
                    tool_input=step.get("tool_input"),
                    depends_on=list(step.get("depends_on", [])),
                    rationale=step.get("rationale"),
                    expected_outcome=step.get("expected_outcome"),
                    risk_hint=step.get("risk_hint"),
                    timeout_seconds=step.get("timeout_seconds"),
                )
            )
        await self.session.flush()
        await self.session.refresh(plan, attribute_names=["steps"])
        return plan

    async def get_plan_step(
        self, plan_id: int, step_id: str
    ) -> AgentPlanStep | None:
        stmt = select(AgentPlanStep).where(
            AgentPlanStep.plan_id == plan_id, AgentPlanStep.step_id == step_id
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_plan_step_by_index(
        self, plan_id: int, step_index: int
    ) -> AgentPlanStep | None:
        stmt = select(AgentPlanStep).where(
            AgentPlanStep.plan_id == plan_id,
            AgentPlanStep.step_index == step_index,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()