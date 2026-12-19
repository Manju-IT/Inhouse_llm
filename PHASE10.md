# Phase 10 — Grounded browser and email workflows

This is a cumulative source release based on Phase 9B. It preserves the application's existing features, configuration keys, migration history, permission/approval model, SQLite data format, and local CPU-first Ollama runtime.

## Upgrade and independent startup

1. Stop your existing backend and frontend. Back up your project, backend/.env, frontend/.env (if present), database and runtime data directory. Extract this archive over the source tree or into a new directory; do not erase your data, browser profile, virtual environment or Ollama models. No migration changes were introduced in Phase 10.
2. Make sure backend/.env contains your existing values. The relevant switches are:

```dotenv
PERSONALOS_ENABLE_BROWSER_AUTOMATION=true
PERSONALOS_INTEGRATIONS_ENABLED=true
PERSONALOS_OLLAMA_CPU_ONLY=true
PERSONALOS_OLLAMA_AGENT_CONTEXT=2048
PERSONALOS_OLLAMA_AGENT_KEEP_ALIVE=30m
```

Keep the same PERSONALOS_DATA_DIR as your current installation. Do not copy .env.example over a working .env. Do not place secrets in source code or logs.

3. In one PowerShell terminal from the project directory:

```powershell
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

4. In a separate terminal:

```powershell
cd frontend
npm run dev
```

If this is a fresh environment, install backend requirements with `python -m pip install -r requirements.txt`, run `python -m playwright install chromium` once if needed, and `npm install` in frontend. These are optional setup commands, not runtime launcher scripts. Your existing environment should already have these dependencies. Run backend with a single worker, no reload during active desktop tasks.

Check the sidebar says **Phase 10 · Email workflows** and the backend status says **Local · Phase 10**. You can verify the backend independently:

```powershell
Invoke-RestMethod http://127.0.0.1:8765/api/v1/health
```

The agent_build value should be `phase10-email-20261218`.

## Browser acceptance scenarios

Use Agent mode. These explicit operations are model-independent; they don't need Ollama generation.

| Prompt / action | Expected outcome |
|---|---|
| Open https://www.wikipedia.org and inspect the search field. | The browser launches or reuses its live dedicated session. The Assistant shows the page title/URL, visible text and identified search fields. |
| List open browser tabs. | Actual tab list, title, URL, tab ID and active marker; an empty inventory is explicitly identified. |
| Read the currently open webpage. | Visible DOM text in the dedicated browser, with truncation stated. If capture fails, an error is returned instead of an empty successful observation. |
| Search Wikipedia for artificial intelligence. | A URL-encoded Wikipedia search in the dedicated browser, with observed results. Google and Bing search requests also have direct routes; these sites can still present network/captcha issues. |
| Close all PersonalOS browser windows manually; then Open https://google.com and read the page. | The old context is marked closed, stale tabs are removed and a new explicit visit starts a new context. If the window closes during a visit, the task reports failure and does not replay it. |
| Open https://googlecom and read the page. | Invalid hostname explanation; no URL correction or navigation is guessed. |
| List open browser tabs after closing the browser. | Verified empty inventory, not a stale tab or silent completion. |

PersonalOS controls its dedicated Playwright browser/profile, not unrelated regular Chrome or Edge tabs. Single-label hosts other than localhost are rejected to prevent missing-dot mistakes. Direct routes do not strip arbitrary compound instructions. General reasoning still uses your selected model and its capabilities. A browser security challenge or sign-in must be handled by the user.

## Gmail and Outlook

Existing provider clients are wired into the agent's direct routing and result UI. Use the Integrations page to connect your account. This requires internet to the provider and authorized OAuth credentials. It does not require a paid LLM or sending your data to an external AI service.

- Gmail: set the Google OAuth client ID and secret in backend/.env and enable Gmail API on the registered Google project. Use the callback URL shown by the app and the correct registered client type.
- Outlook: set the Microsoft OAuth client ID (and secret only if required by the registration), tenant, and the displayed loopback redirect URI. Permit delegated mail read access.
- Use the provider's Connect/sign-in/consent flow. The backend uses its existing credential storage. Never paste your OAuth tokens, passwords or secrets into an agent objective.
- If you're already connected, no additional setup is needed. If authorization expires, reconnect explicitly. An API authorization failure does not silently fall back to a possibly different browser account.

Supported examples:

```text
Find the schedule document in Gmail
Search Gmail for subject:meeting
Search Outlook for invoices
Search Gmail for emails with attachments about schedule
Search Outlook for emails with attachments
Search Gmail for invoice using account 2
```

Use the shown account ID from the Integrations page if several accounts are connected to the same provider. No arbitrary account is chosen. Results contain subject/sender/date/snippet, original source link and true message ID. Click Read message or List attachments to access the exact selected result, or click Open original to view it in a browser. After listing attachments, choose Download attachment; it uses the existing attachment service, policy and extraction limits. The app shows the local path and extraction status. No automatic opening of downloaded executables, outgoing email or deletion is introduced.

Search is bounded and not guaranteed exhaustive. Outlook may return a limited search result set; Gmail metadata can omit attachment flags, so Listing attachments is available for all results. Gmail attachment filtering uses the provider's search query; Outlook filters are reapplied if Graph rejects combined search/filter. Provider API quotas, authorization policy and indexing determine coverage. Message body/results are saved in existing local task history; treat the database as private. Open original links may require browser login to the matching account. The legacy browser-auth account path remains available when explicitly configured, but Phase 10's recommended path is OAuth.

## Implementation changes

- Shared HTTP(S) URL validation, page/context close event handling, closed tab pruning, fresh title inventory, safe relaunch for explicit visits, bounded focus lookup, failure propagation for failed captures, and download events attached to the correct page.
- Browser tool-specific evidence/verification and user-visible page, search field and tab results. A missing requested search field or truncated text is partially completed, not silently verified.
- Direct Gmail/Outlook search, selected mail read/list/download and original links, real account binding, multiple-account ambiguity protection, API error handling, search coverage notes, and grounded frontend actions.
- The existing security and approval paths stay in effect. Unknown or unsupported objectives still route to the adaptive planner, not a fake success.

## Validation and limitations

The source was checked in a Linux build environment with Python 3.12 and an existing dependency environment. New regression tests include URL handling, close-event and stale-tab behavior with mocks, capture failures, evidence and verification, simulated provider results, account ambiguity, plus a real SQLite task pipeline with Ollama deliberately unavailable. Existing runnable unittest regressions were run together (133 passed, one optional Chromium test skipped; the explicit Chromium attempt was blocked by the missing binary). The new Phase 10 suite has 19 passing tests, included in that total. The TypeScript/Vite production build passed. The optional real Chromium smoke test was attempted but the local Chromium executable wrapper had no actual browser binary. Full FastAPI startup could not be verified in this environment because Mako was absent; the historical Phase 7F/G pytest suites require pytest, which was also absent. Install the existing requirements on your laptop and run the listed acceptance scenarios. No claim is made that native Windows automation, actual Gmail/Outlook OAuth, or arbitrary website interaction was live-tested.

For optional tests only (not app startup), run the new unittest module from backend:

```powershell
python -m unittest discover -s tests -p "test_agent_phase10.py" -v
```

A real-browser smoke test is provided under backend/tests/test_phase10_browser_smoke.py. Set PERSONALOS_TEST_CHROMIUM to the path of an installed Chromium executable to run it explicitly; it uses a temporary profile and local HTTP server. It does not touch your personal browser profile.
