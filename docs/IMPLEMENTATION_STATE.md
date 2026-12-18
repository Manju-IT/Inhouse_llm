# Current status: Phase 7G

This document below is a historical Phase 3 snapshot, not the current feature list. For current architecture, upgrade notes, behavior and limitations see [Phase 7G](PHASE_7G.md).

# PersonalOS AI — Implementation State

This document is sufficient to resume development of PersonalOS AI in a
new conversation when accompanied by the current source tree.

## Current phase

**Phase 1 — Foundation: COMPLETE.**
**Phase 2 — Local AI Model Management and Inference: COMPLETE.**
**Phase 3 — Agent Intelligence, Tool Registry and Execution Engine: COMPLETE.**

Phase 4 has **not** been started. No filesystem search/indexing, no
document extraction, no browser automation, no email/cloud integrations,
no desktop control, no OCR, no voice.

## What works today (verifiable)

### Backend

- Boots, applies migrations up to `0003_phase3_agent`, serves
  `/api/v1/*` on `127.0.0.1:8765`.
- Health, info, capabilities, session endpoints.
- User settings CRUD.
- Conversations and messages CRUD.
- Tasks CRUD with `POST /tasks` now **queueing** tasks for the agent.
- **Agent execution**: creating a task actually runs it. The background
  `TaskRunner` polls for queued tasks and hands each one to
  `AgentOrchestrator`, which plans with the local model, executes
  registered tools through the permission layer, gathers evidence,
  verifies, and finalizes with a structured result.
- **Tool registry**: eight real tools registered at startup:
  - `system.date_time`
  - `system.info`
  - `registry.list_tools`
  - `filesystem.list_roots`
  - `filesystem.list_directory`
  - `filesystem.file_metadata`
  - `filesystem.open_file`
  - `browser.open_url`
- **Permissions**: `PermissionService` evaluates ordered scope
  candidates against persisted `permission_policies`, falls back to
  risk-level defaults, and manages approval records with
  fingerprint-binding and expiry.
- **Approvals**: pending approvals surface in the timeline; decision is
  token-gated, fingerprint-checked, expiry-checked, and requeues the
  parent task on grant.
- **Events**: every task state change persists an event with a per-task
  monotonic `seq`; the SSE stream replays persisted events then drains
  the live bus.
- **Recovery**: `decide_resume` prevents replaying side-effecting steps
  after a restart. Unknown tools default to `EXTERNAL_WRITE`, forcing
  user review.
- **Models / inference** (Phase 2): model discovery, metadata, active
  model selection, streaming and non-streaming chat, cancellation,
  provider config.

### Frontend

- **Assistant** page has Chat and Agent modes.
  - Chat mode is Phase 2 behaviour: model picker, streaming, cancel,
    conversation sidebar.
  - Agent mode creates a task via `POST /tasks`, opens an SSE stream to
    `/tasks/{id}/events/stream`, and renders the live plan, step
    activity, observations, approvals, and final result.
- **Tasks** page has a detail dialog with Timeline / Plan / Steps /
  Result tabs, evidence chips, and verification summaries.
- **Models** page is fully functional (Phase 2).
- **Settings**, **Audit**, **Integrations** are functional for the data
  they surface.
- Non-functional pages still render `<UnavailableState />`:
  Search, Computer, Browser, Knowledge, Permissions (interactive).

## What does NOT work yet (explicit)

- **No filesystem search or indexing.** `filesystem.*` tools list,
  stat, and open files but do not search file contents or build an
  index. `app/search/` does not exist.
- **No document extraction** (PDF, Word, Excel, PowerPoint).
- **No semantic or full-text search across files or emails.**
- **No browser automation.** `browser.open_url` opens a URL in the
  default browser but cannot read the page, click, or fill forms.
- **No email or cloud integrations** (Gmail, Outlook, Google Drive,
  Calendar).
- **No Windows desktop control** (pywinauto, UIA, screenshots, OCR).
- **No voice** (faster-whisper, Piper).
- **No automated tests.** Explicitly out of scope until a later phase.
- **No packaging, deployment, Docker, CI/CD.**
- **No multi-user, authentication, or tenancy.**

The Assistant page and Tasks page are explicit about this: their
headers say agent mode uses the currently registered tools, and the
timeline shows the plan as the model proposes it. No fake capabilities
are rendered.

## Repository layout
