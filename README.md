# PersonalOS AI

A local-first, single-user intelligent computer assistant for Windows.

PersonalOS AI interprets natural-language instructions, searches across local
files and (in later phases) email/cloud accounts, performs permitted desktop and
browser operations, and reports verified results with evidence.

## Status

Phase 7I — accumulated Phase 1–7 source with composed desktop workflows, verified foreground binding, generic app discovery and streamed local model planning. Native Windows and connected-account operations require local testing. See [upgrade and diagnostics](docs/PHASE_7I.md).

## Requirements

- Windows 11 (primary target)
- Python 3.11
- Node.js 20+ (for frontend development)
- Ollama (installed locally; required from Phase 2 onward)

## Repository layout

- `backend/` — FastAPI application (Python 3.11).
- `frontend/` — React + TypeScript + Vite UI.
- `scripts/` — Windows PowerShell bootstrap and run scripts.
- `docs/` — Architecture, implementation state, API contracts, dependencies,
  security model.

## Local data

By default all runtime data is stored under the OS user data directory:

- Windows: `%LOCALAPPDATA%\personalos-ai`

This contains the SQLite database, cache, attachments, browser profiles,
and logs. The location can be overridden with `PERSONALOS_DATA_DIR`.

## Quickstart

See `scripts/setup.ps1` (added in a later part of this phase) and the
documentation under `docs/`.

## Constraints

- No paid AI APIs. Local Ollama is the primary model runtime.
- No cloud deployment, Kubernetes, Docker requirement, or CI/CD.
- No arbitrary model-generated code execution.
- All operations are subject to the security and permission layer.

## License

Not specified yet.