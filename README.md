# PersonalOS AI

A local-first, single-user intelligent computer assistant for Windows.

PersonalOS AI interprets natural-language instructions, searches across local
files and connected email/cloud accounts, performs permitted desktop and
browser operations, and reports verified results with evidence.

## Status

Phase 12 — composed mailbox and local document workflows. See [Phase 12 guide](PHASE12.md). Includes the Phase 11.1 secure credential storage hotfix and all preceding workflows. Includes Phase 10 browser and email workflows, OAuth callback fixes, longer explicit webpage reads, and grouped searches across approved local folders and connected Gmail/Outlook accounts. [Upgrade and acceptance guide](PHASE11.md). Native Windows automation and authenticated accounts require testing on the target PC.

## Requirements

- Windows 11 (primary target)
- Python 3.11
- Node.js 20+ (for frontend development)
- Ollama (installed locally; required from Phase 2 onward)

## Repository layout

- `backend/` — FastAPI application (Python 3.11).
- `frontend/` — React + TypeScript + Vite UI.
- `scripts/` — optional standalone Windows PowerShell utilities; never required by the application.
- `companion/` — optional legacy entry point for the backend's built-in Tkinter handoff window.
- `docs/` — Architecture, implementation state, API contracts, dependencies,
  security model.

## Local data

By default all runtime data is stored under the OS user data directory:

- Windows: `%LOCALAPPDATA%\personalos-ai`

This contains the SQLite database, cache, attachments, browser profiles,
and logs. The location can be overridden with `PERSONALOS_DATA_DIR`.

## Quickstart

Use two terminals in the logged-in Windows desktop session. No PowerShell script, helper or all-in-one launcher is required. Reuse your existing Python environment.

**Backend** (from repository root):

```powershell
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

If needed, use `.\.venv\Scripts\python.exe` instead of `python`. Install dependencies once with `python -m pip install -r requirements.txt`. The backend applies migrations automatically. Run one worker without `--reload` to avoid interrupting desktop actions.

**Frontend** (from repository root in a second terminal):

```powershell
cd frontend
npm run dev
```

Run `npm install` first only if dependencies are missing. Open http://127.0.0.1:5173. Use your existing .env files. Ollama is independently managed and required only for model-based planning/chat, not the built-in diagnostic or direct workflows. For desktop automation, enable `PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true` in backend/.env; OCR and visual actions require local Tesseract and their respective feature flags.

In Computer Control, use **Open visual test window**, **Test local OCR**, or **Open optional companion**. You can also request the built-in test window directly in Agent mode. Normal app switching still targets an existing window. See [independent runtime](docs/PHASE_8D_INDEPENDENT_RUNTIME.md) for exact acceptance prompts and [optional scripts](scripts/README.md) for alternatives.

## Constraints

- No paid AI APIs. Local Ollama is the primary model runtime.
- No cloud deployment, Kubernetes, Docker requirement, or CI/CD.
- No arbitrary model-generated code execution.
- All operations are subject to the security and permission layer.

## License

Not specified yet.
