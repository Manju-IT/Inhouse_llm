"""Structured-output driver with bounded repair.

For models that support Ollama's native JSON-schema format we ask the
provider directly. For everything else we use a prompt-side JSON contract
and validate + repair up to N times before giving up.

Rules:

- We never parse arbitrary text into a tool call. Only validated JSON
  that matches the declared Pydantic model is accepted.
- We never execute anything the model returns. Structured output is
  *data*, not a plan.
- On repeated failure we raise :class:`StructuredOutputError` with a
  bounded, user-safe message.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .contracts import ChatRequest, ChatResponse
from .errors import StructuredOutputError


logger = logging.getLogger(__name__)


T = TypeVar("T", bound=BaseModel)


DEFAULT_MAX_REPAIRS = 2


_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)


def _extract_json_candidate(text: str) -> str | None:
    """Extract a JSON object/array from arbitrary text.

    Order of attempts:

    1. Strict parse of the whole text.
    2. Content of the first fenced ```json block.
    3. Content between the first ``{`` and last ``}`` (or ``[`` / ``]``).
    """
    stripped = text.strip()
    if not stripped:
        return None
    try:
        json.loads(stripped)
        return stripped
    except json.JSONDecodeError:
        pass

    fence_match = _FENCE_RE.search(stripped)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            pass

    for opener, closer in (("{", "}"), ("[", "]")):
        start = stripped.find(opener)
        end = stripped.rfind(closer)
        if start != -1 and end > start:
            candidate = stripped[start : end + 1]
            try:
                json.loads(candidate)
                return candidate
            except json.JSONDecodeError:
                continue

    return None


def parse_structured(
    text: str,
    schema_cls: type[T],
) -> T:
    """Extract, parse, and validate JSON from ``text``.

    Raises :class:`StructuredOutputError` if no valid JSON representation
    of the expected shape can be produced.
    """
    candidate = _extract_json_candidate(text)
    if candidate is None:
        raise StructuredOutputError(
            "The model did not return a JSON object.",
            details={"preview": text[:200]},
        )
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(
            f"Invalid JSON: {exc.msg}",
            details={"pos": exc.pos},
        ) from exc

    try:
        return schema_cls.model_validate(parsed)
    except ValidationError as exc:
        raise StructuredOutputError(
            "The model's JSON did not match the required schema.",
            details={"errors": exc.errors()[:5]},
        ) from exc


def _repair_message(schema_cls: type[BaseModel], reason: str) -> str:
    schema_json = json.dumps(
        schema_cls.model_json_schema(), ensure_ascii=False, indent=2
    )
    return (
        f"Your previous response could not be parsed as the required JSON "
        f"schema ({reason}). Respond with ONLY the JSON object. Do not add "
        f"commentary, markdown fences, or extra keys.\n\n"
        f"Required schema:\n{schema_json}"
    )


async def run_structured(
    *,
    chat_call,
    base_request: ChatRequest,
    schema_cls: type[T],
    max_repairs: int = DEFAULT_MAX_REPAIRS,
) -> tuple[T, ChatResponse]:
    """Run a chat request that must return a validated :class:`BaseModel`.

    ``chat_call`` is an ``async def`` that takes a :class:`ChatRequest`
    and returns a :class:`ChatResponse` — this keeps the driver
    independent of any particular provider.

    Returns ``(parsed_model, final_response)``.
    """
    attempts = 0
    request = base_request
    last_error: StructuredOutputError | None = None

    while attempts <= max_repairs:
        response = await chat_call(request)
        content = response.message.content or ""
        try:
            parsed = parse_structured(content, schema_cls)
            return parsed, response
        except StructuredOutputError as exc:
            last_error = exc
            logger.info(
                "structured.attempt_failed",
                extra={"attempt": attempts, "reason": exc.message},
            )

        # Prepare the next request: echo the model's bad answer, then add
        # a repair instruction. Preserve system messages verbatim.
        attempts += 1
        if attempts > max_repairs:
            break
        repair_content = _repair_message(schema_cls, last_error.message)
        request = request.model_copy(
            update={
                "messages": [
                    *request.messages,
                    response.message,
                    # A synthetic user turn asking for the correct output.
                    # The provider will treat this as the latest instruction.
                    base_request.messages[-1].model_copy(update={
                        "role": "user",
                        "content": repair_content,
                    }),
                ],
                "response_mode": "json",
                "response_schema": None,
            }
        )

    raise StructuredOutputError(
        "The model could not be repaired into producing the required JSON.",
        details={"attempts": attempts, "last_reason": last_error.message if last_error else None},
    )