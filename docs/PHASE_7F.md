# Phase 7F — diagnose and fix silent agent timeouts

## Diagnosis: what is confirmed

The Phase 7E hotfix routes the exact command `Open Notepad and type "Hello World"` directly to `desktop.compound_action`. A baseline test using the actual orchestrator, SQLite database and executor with a simulated desktop completed with zero model discovery or chat calls. The earlier HTTP 500 log means the Ollama server accepted a different request and its runner connection closed. The later generic 300-second failure alone cannot locate the stall: the running Windows instance, its task events, and the Ollama server log are not accessible here.

## Changes
- Build marker, desktop feature state and manager initialization in GET /api/v1/health.
- Persisted execution phases before routing, discovery, queue admission, actual model dispatch, response, and desktop stages. Timeout identifies last stage; failed tasks have error values.
- Direct routes never silently fall back to Ollama. Unavailable direct tools fail immediately with the reason.
- Model metadata discovery separated from inference semaphore, bounded model admission and discovery (15 seconds each); overall planner budget 180 seconds, configurable with PERSONALOS_AGENT_PLANNER_TIMEOUT_SECONDS. Default planner output limit reduced to 768 tokens; user-set model preferences retained. Dedicated planner_model now honored. At most two plan attempts; no repair on provider failure.
- Local HTTP client does not inherit system proxy configuration. HTTP 500 runner errors explicitly differentiated from connection failures.
- For Notepad/Calculator, launch fixed Windows system executable, not full installed-app discovery or PATH lookup. No shell invocation.
- Bounded individual desktop phases and 45-second compound tool limit. Require unique newly launched Notepad window, foreground, one readable editor, proven blank content, and read-back verification; if old Notepad is reused without a new window, fail explicitly rather than modifying existing documents. Use literal focused keyboard fallback only for an editor without a writable UIA Value pattern. When verification is uncertain, report partially completed. Calculator display independently verified if UIA exposes it.
- No automatic replay of failed non-retry-safe actions; preserve tool permission checks. If a native action stalls, cancellation cannot kill the Windows call; the pending action is tracked and later actions are blocked until it finishes. Inspect the app before retrying.
- Frontend shows last/current phase and task error; resolved inherited TypeScript build errors.

## Install over your existing Phase 7E project
1. Stop both running dev servers with Ctrl+C. Do not terminate Ollama for the desktop test.
2. Back up your project source. Extract this ZIP, which includes cumulative source from all earlier patches, to a staging directory. Copy the top-level backend, frontend, scripts, docs and README into your existing project (overwrite source files). Keep backend/.env, database, and existing Python/Node dependency directories. The ZIP intentionally contains no runtime data, secrets or environment-specific configuration.
3. Ensure backend/.env contains exactly one line PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true. Keep PERSONALOS_DATA_DIR and approved roots as before. No database deletion or migration reset is needed.
4. Run backend in its own terminal from backend/ with the same virtual environment used before:
   `python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --log-level info`.
   If using backend/.venv, use `.\.venv\Scripts\python.exe` instead of python. Install requirements if missing.
5. Run frontend from frontend/ with `npm install` (if needed) then `npm run dev`.
6. In another PowerShell terminal at project root:
   `Invoke-RestMethod http://127.0.0.1:8765/api/v1/health`
   Expected agent_build is phase7F-20261216 and desktop_enabled and desktop_manager_initialized are true.
7. To inspect latest task without copying an ID:
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\diagnose-agent.ps1`.
8. To trigger a new explicit local Notepad test (leave the desktop unlocked; don't switch focus while it works):
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\diagnose-agent.ps1 -RunNotepadProbe`.
   If the script reports waiting_for_approval, approve the precise requested action in the app if desired.
9. To test Ollama separately (can take minutes on a cold 7B model):
   `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\diagnose-agent.ps1 -ProbeQwen`.
   This is optional and not part of Notepad automation.

## What stage means
- No build marker: wrong/old server on port 8765.
- routing/direct_preflight: task runner is active and checking configuration.
- direct_route: direct operation requires zero model calls.
- model_queue: waiting for another request to release inference slot; not sent.
- model_request: backend is dispatching inference. Terminal log ollama.chat.request_start is immediately before the HTTP call; ollama.chat.response prints status/elapsed.
- model_response: Ollama returned a response; validation/persistence follows.
- desktop_enumeration, desktop_launch, desktop_wait_window, desktop_activate, desktop_foreground, desktop_observe, desktop_type_verify: precise Windows stage.
- task.failed/error: inspect error and last phase; do not just increase max_seconds.

## Tests
Backend tests use real SQLite/FastAPI, task queue, SSE, and real Ollama HTTP adapter with simulated HTTP responses and mocked Windows methods. They do not establish actual UIA compatibility on your Windows machine, actual Qwen throughput, browser login, email integrations, or all possible desktop workflows. Run `python -m pip install pytest pytest-asyncio` and `python -m pytest -q tests` from backend. Frontend build: npm ci then npm run build.

## Windows limitation
A live Windows Notepad window and the installed qwen:7b runner cannot be exercised in the Linux test environment. If the new probe fails, copy its task error and phase lines; these now identify the responsible stage. Do not delete the database, disable protections, or repeatedly rerun a possibly partially performed desktop operation.
