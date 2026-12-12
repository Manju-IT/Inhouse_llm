"""Model capability detection from provider metadata.

Two rules define this module:

1. **Never infer capabilities from the model family name.**
   A model called "qwen3" is not assumed to support tool calling unless
   the provider explicitly says so.
2. **Unknown is a valid state.**
   If the provider does not declare a capability, it is reported as
   ``None``, not ``False`` and not ``True``.

Only ``OllamaProvider`` (in ``ollama.py``) knows how to read Ollama's
``/api/show`` payload. This module only translates that payload into
:class:`ModelCapabilities`.
"""

from __future__ import annotations

from typing import Any

from .contracts import ModelCapabilities


# Names Ollama uses in the ``capabilities`` array of ``/api/show``.
_OLLAMA_CAPABILITY_MAP: dict[str, str] = {
    "completion": "text_generation",
    "tools": "tool_calling",
    "vision": "vision",
    "insert": "text_generation",  # insert mode is still text generation
    "embedding": "embeddings",
}

# Signatures in ``model_info`` that suggest a vision tower is present.
_VISION_ARCH_KEYS = (
    "vision.block_count",
    "vision.embedding_length",
    "vision.image_size",
)


def _get_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    return None


def _context_length_from_model_info(model_info: dict[str, Any]) -> int | None:
    """Extract the training/inference context length from Ollama metadata.

    Ollama puts this under ``<architecture>.context_length`` where
    architecture is ``general.architecture``. Multiple architectures
    may be present (e.g. ``qwen3``); we look for the declared one first,
    then fall back to the first ``*.context_length`` we find.
    """
    arch = model_info.get("general.architecture")
    if isinstance(arch, str):
        value = model_info.get(f"{arch}.context_length")
        if isinstance(value, int) and value > 0:
            return value
    for key, value in model_info.items():
        if key.endswith(".context_length") and isinstance(value, int) and value > 0:
            return value
    return None


def capabilities_from_ollama_show(payload: dict[str, Any]) -> ModelCapabilities:
    """Build :class:`ModelCapabilities` from an Ollama ``/api/show`` payload.

    The ``capabilities`` array is authoritative when present. When it is
    absent, all booleans stay ``None`` (unknown) except ``text_generation``,
    which Ollama implicitly supports for any model it can load — but we
    still mark it ``None`` to stay conservative. Consumers that require a
    specific capability should require an explicit ``True``.
    """
    declared: list[str] = []
    raw_caps = payload.get("capabilities")
    if isinstance(raw_caps, list):
        declared = [c for c in raw_caps if isinstance(c, str)]

    flags: dict[str, bool | None] = {
        "text_generation": None,
        "streaming": None,
        "tool_calling": None,
        "structured_output": None,
        "vision": None,
        "embeddings": None,
        "reasoning": None,
    }
    limitations: list[str] = []

    if declared:
        for cap in declared:
            mapped = _OLLAMA_CAPABILITY_MAP.get(cap)
            if mapped:
                flags[mapped] = True
        # Explicitly mark known-absent capabilities as False so the
        # orchestrator can fall back instead of guessing.
        if "tools" not in declared:
            flags["tool_calling"] = False
        if "vision" not in declared:
            flags["vision"] = False
        if "embedding" not in declared:
            flags["embeddings"] = False

    # Vision heuristic from model_info — advisory only, does not override
    # an explicit ``capabilities`` array.
    model_info = payload.get("model_info")
    if isinstance(model_info, dict) and flags["vision"] is None:
        has_vision_tower = any(key in model_info for key in _VISION_ARCH_KEYS)
        if has_vision_tower:
            flags["vision"] = True

    # Structured JSON output is a prompt-side capability in Ollama; if the
    # model can complete, we can request JSON from it. But JSON-schema mode
    # (``format: <schema>``) is provider-driven, so leave the flag ``None``
    # unless the user has overridden it in preferences.
    if flags["structured_output"] is None and flags["text_generation"] is True:
        flags["structured_output"] = None  # conservative: unknown

    # Reasoning flag: Qwen3 and other models expose ``think`` in Ollama,
    # but the model metadata does not declare it reliably. Mark unknown.
    # The user can override via capability_overrides in Phase 2+ config.

    if not declared:
        limitations.append("model capabilities not declared by provider")

    return ModelCapabilities(
        text_generation=flags["text_generation"],
        streaming=flags["streaming"],
        tool_calling=flags["tool_calling"],
        structured_output=flags["structured_output"],
        vision=flags["vision"],
        embeddings=flags["embeddings"],
        reasoning=flags["reasoning"],
        known_limitations=tuple(limitations),
    )


def parse_context_length_from_show(payload: dict[str, Any]) -> int | None:
    info = payload.get("model_info")
    if isinstance(info, dict):
        return _context_length_from_model_info(info)
    return None