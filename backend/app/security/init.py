"""Security utilities independent of the LLM and HTTP layer.

Modules:

- :mod:`.paths`        — approved-root path validation with symlink/junction
                        resolution and Windows case-insensitivity.
- :mod:`.redaction`    — deterministic redaction of secrets in strings/dicts.
- :mod:`.risk`         — risk level definitions and approval requirements.
- :mod:`.permissions`  — permission decision model layered on policies.
- :mod:`.session`      — per-run session token generation and constant-time
                        comparison.

Nothing in this package imports the LLM layer or mutates application state.
"""