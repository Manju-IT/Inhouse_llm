"""LLM-driven planner.

Produces a :class:`AgentPlanDraft` from a user objective and the live
tool registry. The planner:

1. Builds a system prompt that contains the current tool catalog.
2. Asks the model for a single JSON plan via ``run_structured`` (native
   JSON mode plus bounded repair).
3. **Semantically validates** the plan against the registry
   (dependencies, tool ids, contiguous indices, argument shape).
4. On validation failure, retries once with the specific error appended.
5. Raises :class:`PlanValidationError` if the model still cannot produce
   a valid plan.

The planner does not execute any step. It also does not decide approval
— the executor consults the permission layer per step.
"""

from __future__ import annotations

import logging
from typing import Sequence

from ..database.models import Task
from ..llm.contracts import ChatMessage, ChatRequest
from .model_options import planner_think
from ..llm.errors import ProviderError, StructuredOutputError
from ..llm.manager import LLMManager
from ..llm.structured import run_structured
from ..tools.registry import ToolRegistry
from .contracts import AgentPlanDraft, PlanStep
from .prompts import (
    build_planner_system_prompt,
    build_replan_user_prompt,
    build_user_prompt,
    summarize_plan_for_prompt,
)


logger = logging.getLogger(__name__)


_MAX_PLAN_STEPS = 24
_MAX_REPAIR_ATTEMPTS = 2


class PlanValidationError(Exception):
    code = "invalid_plan"

    def __init__(self, message: str, *, details: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class Planner:
    def __init__(
        self,
        *,
        manager: LLMManager,
        registry: ToolRegistry,
        model_name: str,
        temperature: float = 0.2,
        context_length: int = 4096,
        output_limit: int = 768,
        progress=None,
    ) -> None:
        self.manager = manager
        self.registry = registry
        self.model_name = model_name
        self.temperature = temperature
        self.context_length = context_length
        self.output_limit = output_limit
        self.progress = progress

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def plan(
        self,
        *,
        task: Task,
        conversation: list[tuple[str, str]] | None = None,
        extra_context: dict | None = None,
    ) -> AgentPlanDraft:
        system = build_planner_system_prompt(self.registry, task.instruction)
        user = build_user_prompt(
            instruction=task.instruction,
            conversation=conversation,
            extra_context=extra_context,
            max_steps=self._max_steps_for(task),
        )
        return await self._request_and_validate(
            system=system,
            user=user,
            max_steps=self._max_steps_for(task),
        )

    async def replan(
        self,
        *,
        task: Task,
        previous_plan: AgentPlanDraft,
        observations: Sequence[dict],
        replan_reason: str,
        remaining_iterations: int,
    ) -> AgentPlanDraft:
        system = build_planner_system_prompt(self.registry, task.instruction)
        user = build_replan_user_prompt(
            instruction=task.instruction,
            previous_plan_summary=summarize_plan_for_prompt(previous_plan),
            observations=list(observations),
            replan_reason=replan_reason,
            max_steps=min(self._max_steps_for(task), max(1, remaining_iterations)),
            remaining_iterations=remaining_iterations,
        )
        return await self._request_and_validate(
            system=system,
            user=user,
            max_steps=min(self._max_steps_for(task), max(1, remaining_iterations)),
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _max_steps_for(self, task: Task) -> int:
        return max(1, min(_MAX_PLAN_STEPS, task.max_iterations))

    async def _request_and_validate(
        self,
        *,
        system: str,
        user: str,
        max_steps: int,
    ) -> AgentPlanDraft:
        last_error: PlanValidationError | None = None
        current_user = user

        for attempt in range(1, _MAX_REPAIR_ATTEMPTS + 1):
            try:
                draft = await self._request_once(system=system, user=current_user)
                self._validate(draft, max_steps=max_steps)
                return draft
            except PlanValidationError as exc:
                if exc.details.get("provider_failure"):
                    raise
                last_error = exc
                logger.info(
                    "planner.validation_failed",
                    extra={"attempt": attempt, "reason": exc.message},
                )
                current_user = (
                    f"{user}\n\n"
                    "Your previous response failed validation:\n"
                    f"  {exc.message}\n"
                    "Produce a corrected plan. Fix every issue listed."
                )

        assert last_error is not None
        raise last_error

    async def _request_once(
        self, *, system: str, user: str
    ) -> AgentPlanDraft:
        request = ChatRequest(
            model=self.model_name,
            messages=[
                ChatMessage(role="system", content=system),
                ChatMessage(role="user", content=user),
            ],
            temperature=self.temperature,
            context_length=self.context_length,
            output_limit=self.output_limit,
            response_mode="json",
            tools=None,
            think=planner_think(self.model_name),
            keep_alive="30m",
        )

        async def chat_call(req):
            if self.progress:
                return await self.manager.chat(req, queue_timeout=15.0, progress=self.progress)
            return await self.manager.chat(req)

        try:
            parsed, _ = await run_structured(
                chat_call=chat_call,
                base_request=request,
                schema_cls=AgentPlanDraft,
                max_repairs=0,
            )
        except StructuredOutputError as exc:
            raise PlanValidationError(
                f"The planner did not return a valid JSON plan: {exc.message}",
                details=exc.details,
            ) from exc
        except ProviderError as exc:
            raise PlanValidationError(
                f"Local model request failed: {exc.message}",
                details={"code": exc.code, "provider_failure": True},
            ) from exc
        return parsed

    def _validate(self, draft: AgentPlanDraft, *, max_steps: int) -> None:
        steps = draft.steps

        if len(steps) > max_steps:
            raise PlanValidationError(
                f"Plan has {len(steps)} steps but at most {max_steps} are allowed."
            )

        # 1. Unique step_id + contiguous step_index starting at 0.
        seen_ids: set[str] = set()
        for expected_index, step in enumerate(steps):
            if step.step_index != expected_index:
                raise PlanValidationError(
                    f"Step {step.step_id} has step_index {step.step_index}; "
                    f"expected {expected_index}. Step indexes must be "
                    "contiguous and start at 0."
                )
            if step.step_id in seen_ids:
                raise PlanValidationError(
                    f"Duplicate step_id: {step.step_id}."
                )
            seen_ids.add(step.step_id)

        # 2. Dependency validity: only earlier step_ids.
        for index, step in enumerate(steps):
            allowed = {s.step_id for s in steps[:index]}
            unknown = [dep for dep in step.depends_on if dep not in allowed]
            if unknown:
                raise PlanValidationError(
                    f"Step {step.step_id} depends on {unknown}, which are "
                    "not earlier step_ids in the plan."
                )
            if step.step_id in step.depends_on:
                raise PlanValidationError(
                    f"Step {step.step_id} cannot depend on itself."
                )

        # 3. Kind-specific rules.
        for step in steps:
            if step.kind.value == "tool_call":
                self._validate_tool_call_step(step)
            elif step.kind.value in ("final", "ask_user"):
                if step.tool_id is not None:
                    raise PlanValidationError(
                        f"Step {step.step_id} has kind '{step.kind.value}' "
                        "but specifies a tool_id. That is not allowed."
                    )
                if not step.description.strip():
                    raise PlanValidationError(
                        f"Step {step.step_id} of kind '{step.kind.value}' "
                        "must include a description."
                    )

    def _validate_tool_call_step(self, step: PlanStep) -> None:
        if not step.tool_id:
            raise PlanValidationError(
                f"Step {step.step_id} has kind 'tool_call' but no tool_id."
            )
        tool_cls = self.registry.get(step.tool_id)
        if tool_cls is None:
            raise PlanValidationError(
                f"Step {step.step_id} references unknown tool_id "
                f"'{step.tool_id}'. Only tools in the catalog may be used."
            )
        try:
            tool_cls.input_schema.model_validate(step.tool_input or {})
        except Exception as exc:
            raise PlanValidationError(
                f"Step {step.step_id}'s tool_input does not satisfy "
                f"'{tool_cls.id}' input schema: {exc}"
            ) from exc