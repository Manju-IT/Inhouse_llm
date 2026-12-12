# PersonalOS AI — Architecture

## Status

Phases 1–3 are complete:

- **Phase 1** — Foundation and application infrastructure.
- **Phase 2** — Local AI model management and inference (Ollama).
- **Phase 3** — Agent intelligence, tool registry, and execution engine.

No filesystem search/indexing, browser automation, email/cloud
integrations, desktop control, OCR, or voice code exists yet.

## Overview

PersonalOS AI is a local-first, single-user intelligent computer
assistant. It is a **modular monolith**: FastAPI backend, React/TypeScript
frontend, SQLite persistence, local Ollama inference, and a bounded
agent execution engine that only invokes registered tools through the
permission layer.

Nothing depends on paid cloud services, containers, or orchestrators.
All inference is local. The frontend talks only to the loopback backend.

## Layered view
