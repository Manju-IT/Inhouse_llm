Phase 9B initial reliability update

Extract over Phase 9; preserve .env, database, virtual environment and model files.
Start backend and frontend independently as before. New defaults: CPU-only Ollama,
2048 agent context, 30m keep-alive. These can be overridden in backend/.env.
Enable browser automation using PERSONALOS_ENABLE_BROWSER_AUTOMATION=true.
Explicit URL visit/read/search-field inspection uses a registered approved browser
workflow without model inference. Other objectives still use adaptive planning.
A 60-second planner cooldown follows recognized runner failures/timeouts.
Prompt compaction is heuristic, not exact tokenizer budgeting.
No automatic fallback model switching, indexing coordination, polling redesign,
or new diagnostic UI in this release. Live Windows/Playwright and frontend build
not verified. Ten Phase 9/9B unit tests passed; backend Python compilation passed.
