# Optional PowerShell utilities

Nothing in the normal backend/frontend workflow requires these files. Start the two services directly as described in the root README. Each standalone utility resolves its own repository paths and only needs the listed prerequisites. Run only a utility you actually want to use.

| File | Purpose / prerequisite |
|---|---|
| setup.ps1 | Optional one-time bootstrap (Python, Node/npm). Self-contained; creates missing env files and venv, installs dependencies and migrates. |
| install-deps.ps1 | Optional dependency installation; existing backend venv and Node/npm. |
| init-db.ps1 | Optional migration check; working backend venv. Normal backend startup migrates automatically. |
| run-backend.ps1 | Optional launcher for backend; backend venv and installed dependencies. |
| run-frontend.ps1 | Optional frontend launcher; Node/npm and installed frontend dependencies. |
| run-visual-probe.ps1 | Optional standalone synthetic test window; Python with Tcl/Tk. The app can open this window itself. |
| run-companion.ps1 | Optional foreground handoff GUI; Python with Tcl/Tk and backend running. The GUI is also available from Computer Control. |
| diagnose-ocr.ps1 | Optional terminal OCR test; configured backend environment. Equivalent synthetic diagnostic in Computer Control. |
| diagnose-agent.ps1 | Optional terminal status/model diagnostics; running backend. |
| run-all.ps1 | Explicit convenience aggregate only; starts run-backend and run-frontend in separate terminals, optionally companion. |
| stop-all.ps1 | Optional for processes started through those launchers and their recorded PID files. For manually started services use Ctrl+C in each terminal. |

No wrapper installs a new Ollama model by default. A usable local model is still needed for AI-based objectives.
