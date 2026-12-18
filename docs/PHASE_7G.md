# Phase 7G — adaptive local agent and reliability

## Confirmed diagnosis

The Phase 7F execution log shows an Ollama generation timeout, followed by
SQLite OperationalError/database locked during both normal finalization and
the fallback error handler. The process still returned health/task GETs
after that failure. The later browser connection error was not captured
well enough to attribute to a particular process crash. Calculator's
foreground activation failed, whereas the user's Notepad workflow passed.

The indexer was holding a writer transaction across file extraction and
a batch of up to 50 files. This can block every task-state writer in SQLite.
7G commits before extraction and commits each file's short database update.
The terminal recovery operation alone retries busy/locked writes using a
fresh, atomic BEGIN IMMEDIATE transaction. On startup, tasks still marked
running are interrupted with a recorded event; uncertain actions are not replayed.

## Architecture

- Exact filename lookups and the verified Notepad/Calculator workflows
  remain fast paths. They don't need Ollama.
- Other operational objectives use an adaptive, one-action JSON decision.
  The local model selects a registered tool or reports completion/asks a
  question. The executor checks the tool schema, permissions, time budget
  and concrete observed window/control identifiers. Each action is saved
  in a new plan revision. The next model call receives actual saved tool
  output, including current window handles and observation IDs.
- UI Automation Invoke/Value patterns permit programmatic access without
  requiring foreground. Calculator first tries fully identified, enabled
  UIA buttons; only falls back to verified foreground keyboard input if
  no UIA sequence is available, before any action has occurred. Result
  read-back is required for verified Calculator completion.
- Unknown generic UI interactions that could modify data, submit a form,
  or click a destructive button require exact-argument confirmation in
  Assistant (or Permissions). Safe discovery/observation does not. No
  arbitrary shell execution, privilege escalation or coordinate guessing
  is enabled. Declining a requested action interrupts the task.
- General goals that the model thinks are done are labelled model-assessed
  / partially completed rather than certifying arbitrary success.
  Direct verified workflows retain their completed status.
- Cancellation polls independently of inference. Native in-flight Windows
  calls may finish after cancellation; review the affected window.
- The UI uses short persisted-event polls instead of long-lived SSE task
  connections. It reconnects with a sequence cursor; a connection issue
  is distinct from task failure. Additional tasks can enter the serial queue.
- Health identifies the actual build and task-runner availability.
  Backend launch detects an occupied configured port instead of silently
  using an old process. The run-all script quotes repository paths with spaces.

## Upgrade from 7F (keep local data)

1. Stop the old backend and frontend using Ctrl+C in their own terminals.
   Do not run two backends against the same SQLite database.
2. Extract the archive into a temporary folder. Overwrite the project's
   backend, frontend, scripts, docs and README source files. Keep existing
   backend/.env, frontend/.env, .venv, node_modules and the SQLite database.
   Do not delete the DB or its WAL files. The archive contains no private
   database, runtime data, credentials or installed dependencies.
3. In backend/.env, keep your original approved search roots/data directory;
   check the following values (replace existing lines, don't duplicate):
   PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true
   PERSONALOS_MAX_TOOL_ITERATIONS=20
   PERSONALOS_MAX_EXECUTION_SECONDS=600
   PERSONALOS_AGENT_PLANNER_TIMEOUT_SECONDS=180
   PERSONALOS_OLLAMA_REQUEST_TIMEOUT_SECONDS=120
   These budgets are upper bounds, not expected runtimes. Existing tasks
   retain their saved budgets; submit a new task for the new defaults.
4. Start the backend with your existing Python venv from backend:
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --log-level info
   Start frontend from frontend: npm run dev. Hard refresh the browser.
5. From project root run:
   powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\diagnose-agent.ps1
   Check health agent_build=phase7G-20261216, task_runner_active=true,
   desktop_enabled=true and desktop_manager_initialized=true.
   If the backend fails to launch, inspect its console first.
6. Test the original Calculator and Notepad prompts (as direct actions).
   Test an adaptive request: "Open Paint and tell me which tools are visible
   in its toolbar." This requires Qwen and makes no changes to a document.
   Check model_queue, model_request, model_response, tool_preflight and
   subsequent plan revisions. Report actual task ID if a stage fails.

## Test coverage and limitations

The regression suite exercises actual SQLite, FastAPI, agent worker,
execution persistence, local HTTP adapter (simulated Ollama responses),
indexing/extraction lock release, interrupted-task recovery, a mocked
adaptive Paint workflow, and simulated Calculator UIA invocation without
foreground. The frontend TypeScript/Vite production build is checked.

The actual Windows Calculator/Notepad/UIA trees and Qwen 7B runner
cannot be executed on the Linux test environment. User confirmed
Notepad working under 7F; live verification of 7G on Windows remains needed.
Application accessibility varies. Custom-drawn, elevated, remote-desktop,
and protected windows may not expose usable controls. A 7B CPU model
can take time and may choose a wrong action; schema validation and
read-back checks mitigate, not eliminate, that limitation. Gmail/Outlook
and browser sessions still require their own configuration, credentials
or login. This is not a universal unrestricted Windows robot.

Run tests from backend:
  python -m pip install pytest pytest-asyncio
  python -m pytest -q tests
Build frontend from frontend:
  npm ci
  npm run build
