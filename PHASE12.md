# Phase 12 — Composed mailbox and local document workflows

Cumulative full source from Phase 11.1, with the Windows credential storage fix
preserved. No migrations or new runtime dependencies. Existing Gmail connection
remains in your Windows credential store and database when the same data directory
and settings are used.

## Upgrade
Stop both running processes, back up project/data and .env files, extract the
archive over the source tree and retain your Python environment, frontend dependencies,
settings and existing runtime data. Do not delete the database or reconnect Gmail
unless the app indicates its authorization expired.

Backend (one worker, from backend):
```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```
Frontend (from frontend):
```powershell
npm run dev
```
No scripts required. Sidebar: Phase 12 · Composed workflows. Health build:
phase12-composed-mail-20261218.

## Direct prompts

- Find attachment "schedule.pdf" in Gmail and download and read it
- Find schedule in Gmail and download attachment "schedule.pdf" and read it
- Find schedule in Gmail and download its attachment and read it
- Find the schedule document in Gmail and list attachments
- Find schedule in Gmail and read the email

Replace schedule.pdf with a real exact attachment name. The first form uses Gmail's
filename operator as well as the actual attachment-name comparison. Subject/body
search alone is not guaranteed to identify the right document; use specific terms
or explicit filenames. The workflow does not use an LLM to choose a private mailbox
item or invent IDs. If multiple accounts exist, add "using account 1" (actual ID)
immediately after Gmail and before "and".

## Execution and safety

1. Search the selected authorized mailbox, up to eight messages.
2. For attachment download, inspect actual non-inline attachment metadata for the
   returned candidate messages. Each listing respects its own permission policy.
3. Select an exact attachment filename (if supplied); otherwise consider all
   non-inline attachments. Only a unique candidate in the returned search scope
   with no omitted pages or skipped/failed listings may be downloaded automatically.
   The result scope is bounded, not a guarantee about the whole mailbox.
4. Bind provider/account/message/attachment IDs from the current task's persisted
   execution output. The existing download tool and its permissions/approval
   fingerprint apply. Resume after approval without repeating completed search.
5. Download into the existing local attachments directory and return the extracted
   text, path and extraction status. Truncated/unsupported/failed extraction is
   partial if the user explicitly asked to read the document.

If ambiguous or coverage is incomplete, the task stops partially completed with
candidate cards and explicit Download and extract text buttons. For read/list
workflows, only an unambiguous single message is read/listed automatically.
If no account is connected, the existing clear error remains. Outlook is optional;
no setup is required to use Gmail. Browser-only account results are not automatically
bound in composed workflows.

The child lookups in combined search and attachment discovery run serially because
the executor shares one AsyncSession, with a fixed overall time budget. They report
skipped work rather than running unbounded. Prior source groups remain available.

Scope: this release combines mailbox search, attachment metadata, local retrieval
and document extraction, plus email read/list. It does not implement arbitrary
cross-application workflows, automatic summarization, automatic launching of
downloaded files or arbitrary file edits, sending email, or deleting messages.
Other unsupported objectives still use the existing adaptive agent.

## Test notes
The new tests use real SQLite task persistence and mock provider responses and
attachment extraction. They cover the direct route, multi-message selection,
ambiguity and pagination, child permission denial, partial extraction, reading and
listing a unique message, and approval/resume with the exact attachment identity.
Live Gmail, Outlook, Windows native automation and local extraction of your own
attachment must still be tested on your machine.
