# Phase 11.1 — Windows credential storage hotfix

The reported Phase 11 log confirms the Google token exchange and userinfo
endpoint both returned HTTP 200. The callback failed while saving credentials.
The former logger captured only the generic exception type, not its native
error number, so the exact Windows error is not proven. The implementation
stored the entire token bundle (including an unused ID token) in one generic
credential; Windows limits generic credential blobs to 2560 bytes.

The new shared credential store:
- Does not retain the unused ID token.
- Stores small JSON credentials in the existing format; large ones in bounded
  900-character ASCII segments inside the existing OS credential store.
- Uses a versioned manifest, unique generation and account namespace, verifies
  every segment, and checks integrity on read.
- Publishes the new manifest only after writing all segments. Failed writes
  attempt rollback; previous generations are cleaned after successful publish.
- Reads previous unsegmented credentials. Disconnect removes current segments
  and the manifest; no plaintext file or database fallback.
- Exercises a large synthetic token in its credential test rather than only a
  short password. Logs the operation, exception type and native error number
  if available, not token contents.
- Applies to all OAuth providers sharing CredentialStore.

Use one backend process as before. A crash or failed cleanup can leave unused
segments in Windows Credential Manager; the active pointer remains the source
of truth. Existing OAuth consent/account data and database are not deleted.

## Upgrade

Stop backend and frontend. Back up the project, data directory and .env files.
Extract the full source release into the project directory, keeping your existing
virtual environment and environment files. No migration, extra Python package,
scripts or credential reconfiguration is necessary. Start backend and frontend
separately as previously documented. Check the sidebar says Phase 11.1 and
/api/v1/health returns agent_build phase11-credentials-20261218.

Use Integrations to start a fresh Gmail connection. Do not reuse the old callback.
Then try "Find the schedule document in Gmail". If a credential error remains,
use the credential storage check in Integrations and share only the sanitized
integration.credential_operation_failed log entry (operation, winerror,
error_type, payload_chars), never tokens or callback URLs. Windows Credential
Manager must be usable in the signed-in desktop session.

The local tests emulate a limited OS keyring; live Windows Credential Manager,
Google OAuth and actual Outlook authorization need target-machine verification.
