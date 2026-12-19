# Phase 11 — OAuth reliability and cross-source search

Cumulative source distribution from Phase 10. No schema migration or data reset is needed.

## What was fixed

- The supplied OAuth callback traceback shows a Python TypeError in OAuthStateRepository.consume: SQLite provided an offset-naive timestamp, compared to offset-aware UTC. The error occurred before token exchange. State validation and consumption now use a single conditional database update; expired, mismatched and already-consumed state is rejected, including concurrent replay.
- Gmail/Outlook now check the granted mail-reading scope after token exchange, before persisting credentials. The supplied callback showed identity scopes only; that can be a separate authorization problem. The callback now prevents caching and sets no-referrer. JSON access logs redact callback query parameters.
- Permission overrides previously tried to import a nonexistent repository class; the decision logic now uses its existing matching-scope query.
- Browser search/visit success is independent of the preview text length. Explicit page reads request up to 50,000 characters (rather than the compact 5,000-character observation). Longer pages are still honestly marked truncated; hidden content, PDFs and unrendered dynamic content are not guaranteed to be captured. Browser search results are a page observation, not an AI-generated summary.

## Independent startup

Stop both existing processes. Back up the current project, backend/.env, frontend/.env if present, and your configured data directory (including the database and browser profiles). Extract the archive into the existing project root or a clean project folder and restore the existing .env configuration. Do not delete the old database or credentials. Reuse your Python environment or install requirements if necessary.

Terminal 1 (backend directory):
```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Terminal 2 (frontend directory):
```powershell
npm run dev
```

Install frontend packages with npm install if needed. Open http://127.0.0.1:5173 and confirm Phase 11. The health endpoint returns agent_build phase11-federated-20261218. No PowerShell helper script is required. Use one backend worker in your logged-in Windows Desktop session. Preserve your model selection and CPU-first settings.

## Reconnect Gmail and Outlook

Use a fresh Connect flow from Integrations; do not reuse the old OAuth URL. Preserve existing client credentials in backend/.env, enable the Gmail API for your Google project, and ensure the OAuth consent configuration requests https://www.googleapis.com/auth/gmail.readonly. Grant mail access at the consent screen (identity/profile access alone is insufficient). If using an OAuth test audience, ensure your account is an allowed test user. Use the displayed callback URI and the configured client type. For Outlook use the registered Microsoft Graph delegated Mail.Read permission and loopback redirect shown by the app. Use the provider's consent screen rather than entering passwords into the agent. Provider/account policies may still prevent consent.

Once connected, test:
- Find the schedule document in Gmail
- Search Outlook for invoices
- Read message / List attachments on a returned result
- Download attachment on the selected attachment (local storage and existing approvals)

## New Phase 11: cross-source search

Examples:
- Find resume everywhere
- Search invoices across Gmail and Outlook
- Find schedule in local files, Gmail and Outlook
- Find G-II.pdf across all connected sources

This route runs without Qwen. It searches approved local roots for filenames and indexed extracted contents, and authorized API-connected Gmail and Outlook accounts (up to four per provider). It uses existing provider tools and checks individual permission policies; actions requiring additional approval are skipped and can be requested separately. Searches are bounded, with up to ten hits per child by default, and grouped by source/account. Missing integrations, incomplete filename coverage, permissions and failed providers are reported; other available sources still return results. Count deduplicates file paths; result groups may show the same file in both filename and content matches. Email actions use the real provider message and account identity. File results offer Explorer reveal and open actions subject to normal permission checks. No automatic email sending, deletions or downloads in this workflow. The local index is not exhaustive, and unconnected services are not searched. No AI service receives the search data.

## Acceptance checks

- Open https://www.wikipedia.org and inspect the search field.
- Search Wikipedia for artificial intelligence. (completed if navigation is verified; preview may be truncated)
- Read the currently open webpage. (up to 50,000 characters; partial if still truncated)
- List open browser tabs. (dedicated PersonalOS session only)
- Connect Gmail with mail read grant and search; repeat for Outlook.
- Run multi-source search with one provider disconnected. Other results should remain visible and status indicate partial coverage.
- Check Notepad, Calculator, local file reveal and prior permissions continue working.

## Verification boundary

The regression suite uses real SQLite and mocked provider/network operations. The OAuth state expiry/replay, missing-grant handling, and direct cross-source task pipeline were tested, but real provider sign-in, Windows Credential Manager, desktop automation, and real Chromium must be validated on your PC. The project is not an unrestricted Windows agent: unsupported requests still need the local planner and applicable tools/permissions. See prior phase guides for their setup details. Explicit test commands are optional:
```powershell
python -m unittest discover -s tests -p "test_agent_phase11.py" -v
```
