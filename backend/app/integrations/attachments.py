"""Attachment download + document extraction bridge.

Ties integration providers (Gmail, Outlook, Google Drive) to the Phase 4
document extractor pipeline. Responsibilities:

- Enforce destination bounds: save under
  ``settings.attachments_dir / <provider> / <account_key_hash>`` so a
  malicious account_key cannot escape the directory.
- Sanitize account keys used as path components.
- Delegate size/extension validation to the provider (each provider
  already enforces its own limits; this bridge does not duplicate them
  but does enforce a final upper bound on any file handed to the
  extractor).
- Detect duplicates via ``content_hash`` when the same attachment is
  retrieved twice within a task. This is a per-request cache, not a
  persistent index: the goal is to avoid re-parsing a file the agent
  already downloaded in the same task, not to deduplicate attachments
  globally.
- Extract text via :class:`ExtractorRegistry` directly. We do not go
  through :class:`DocumentService.extract` because that method requires
  the path to be inside an approved root. Attachment temp files live
  under ``settings.attachments_dir`` which is *not* in approved roots
  (by design — approved roots are user-facing folders, not internal
  storage).
- Return an :class:`EnrichedAttachment` with full provenance so the
  agent can cite the original email or Drive file in its evidence.
- Clean up temp files on demand via :meth:`purge`.

The service is process-wide and stateless apart from an in-memory dedupe
cache. It is safe to share across tasks.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import Settings
from ..database.enums import ExtractionStatus
from ..database.models import IntegrationAccount
from ..documents.registry import ExtractorRegistry
from ..documents.types import ExtractedSection, ExtractionResult, finalize_result
from ..filesystem.type_detection import detect_from_path
from .contracts import AttachmentContent, AttachmentRef
from .errors import (
    IntegrationError,
    IntegrationNotFoundError,
    IntegrationUnavailableError,
)
from .registry import IntegrationRegistry


logger = logging.getLogger(__name__)


# --- Constants -------------------------------------------------------

_BAD_PATH_COMPONENT_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]')
_ACCOUNT_KEY_MAX_LEN = 64


# --- Public result type ---------------------------------------------


@dataclass(frozen=True)
class EnrichedAttachment:
    """A downloaded attachment plus its extracted text and provenance.

    Everything an agent tool needs to return a structured observation:
    the local file, the extracted text (or a status explaining why not),
    and the exact source it came from so the user can verify it.
    """

    provider: str
    account_key: str
    item_id: str
    attachment_id: str
    filename: str
    mime_type: str | None
    size_bytes: int
    content_hash: str | None
    local_path: str
    parent_title: str | None
    parent_url: str | None

    extraction_status: ExtractionStatus
    extracted_text: str
    extracted_char_count: int
    extracted_word_count: int
    extracted_sections: int
    document_kind: str
    truncated: bool
    page_count: int | None = None
    sheet_count: int | None = None
    slide_count: int | None = None
    extraction_error: str | None = None
    deduped: bool = False


# --- Service ---------------------------------------------------------


class AttachmentService:
    def __init__(
        self,
        *,
        settings: Settings,
        extractor_registry: ExtractorRegistry,
        integration_registry: IntegrationRegistry,
    ) -> None:
        self.settings = settings
        self.extractor_registry = extractor_registry
        self.integration_registry = integration_registry
        # In-memory dedupe cache: content_hash → EnrichedAttachment
        # (metadata only; the local file is not re-downloaded).
        self._cache: dict[str, EnrichedAttachment] = {}

    # ------------------------------------------------------------------
    # Public entry
    # ------------------------------------------------------------------

    async def fetch_and_extract(
        self,
        *,
        account: IntegrationAccount,
        item_id: str,
        attachment_id: str,
        max_extracted_chars: int | None = None,
    ) -> EnrichedAttachment:
        """Download an attachment and run it through the extractor.

        Raises :class:`IntegrationError` (or a subclass) if the provider
        fails. Raises :class:`IntegrationNotFoundError` if the attachment
        is not present on the item.
        """
        provider = self.integration_registry.require(account.provider)
        dest_dir = self._provider_dest_dir(provider=account.provider, account_key=account.account_key)

        try:
            content: AttachmentContent = await provider.download_attachment(
                account,
                item_id=item_id,
                attachment_id=attachment_id,
                dest_dir=dest_dir,
            )
        except (IntegrationError, IntegrationNotFoundError, IntegrationUnavailableError):
            raise
        except Exception as exc:
            logger.exception(
                "attachment.download_failed",
                extra={
                    "provider": account.provider,
                    "item_id": item_id,
                    "attachment_id": attachment_id,
                },
            )
            raise IntegrationError(
                f"Attachment download failed: {type(exc).__name__}",
                code="attachment_download_failed",
            ) from exc

        parent_url = None
        try:
            parent_url = await provider.open_url(account, item_id)
        except Exception:
            # open_url is best-effort; a failure to construct a link must
            # not abort the extraction that already succeeded.
            parent_url = None

        # Dedupe by content hash.
        if content.content_hash and content.content_hash in self._cache:
            cached = self._cache[content.content_hash]
            # Attach fresh provenance but reuse the extracted text and
            # section counts — the payload is byte-identical.
            enriched = EnrichedAttachment(
                provider=content.provider.value,
                account_key=content.account_key,
                item_id=content.item_id,
                attachment_id=content.attachment.attachment_id,
                filename=content.attachment.filename,
                mime_type=content.attachment.mime_type,
                size_bytes=content.size_bytes,
                content_hash=content.content_hash,
                local_path=cached.local_path,
                parent_title=content.parent_title or cached.parent_title,
                parent_url=parent_url or cached.parent_url,
                extraction_status=cached.extraction_status,
                extracted_text=cached.extracted_text,
                extracted_char_count=cached.extracted_char_count,
                extracted_word_count=cached.extracted_word_count,
                extracted_sections=cached.extracted_sections,
                document_kind=cached.document_kind,
                truncated=cached.truncated,
                page_count=cached.page_count,
                sheet_count=cached.sheet_count,
                slide_count=cached.slide_count,
                extraction_error=cached.extraction_error,
                deduped=True,
            )
            logger.info(
                "attachment.dedupe_hit",
                extra={
                    "provider": content.provider.value,
                    "content_hash": content.content_hash,
                    "filename": content.attachment.filename,
                },
            )
            return enriched

        # Extractor path is bounded by a hard max. Provider already
        # enforced its own limit, but the extractor's max_chars is a
        # separate concern.
        cap_chars = min(
            max_extracted_chars or self.settings.index_max_extracted_chars,
            self.settings.index_max_extracted_chars,
        )

        detected = detect_from_path(content.local_path)
        document_kind = detected.document_kind

        extraction = await self._extract(
            path=content.local_path,
            document_kind=document_kind,
            max_chars=cap_chars,
        )

        extracted_text = "\n\n".join(s.text for s in extraction.sections)
        enriched = EnrichedAttachment(
            provider=content.provider.value,
            account_key=content.account_key,
            item_id=content.item_id,
            attachment_id=content.attachment.attachment_id,
            filename=content.attachment.filename,
            mime_type=content.attachment.mime_type,
            size_bytes=content.size_bytes,
            content_hash=content.content_hash,
            local_path=str(content.local_path),
            parent_title=content.parent_title,
            parent_url=parent_url,
            extraction_status=extraction.status,
            extracted_text=extracted_text,
            extracted_char_count=extraction.total_chars,
            extracted_word_count=extraction.total_words,
            extracted_sections=len(extraction.sections),
            document_kind=extraction.document_kind,
            truncated=extraction.truncated,
            page_count=extraction.page_count,
            sheet_count=extraction.sheet_count,
            slide_count=extraction.slide_count,
            extraction_error=extraction.error_message,
            deduped=False,
        )

        if content.content_hash:
            self._cache[content.content_hash] = enriched

        logger.info(
            "attachment.extracted",
            extra={
                "provider": content.provider.value,
                "filename": content.attachment.filename,
                "document_kind": extraction.document_kind,
                "status": extraction.status.value,
                "chars": extraction.total_chars,
                "words": extraction.total_words,
            },
        )
        return enriched

    # ------------------------------------------------------------------
    # Extraction dispatch
    # ------------------------------------------------------------------

    async def _extract(
        self,
        *,
        path: Path,
        document_kind: str,
        max_chars: int,
    ) -> ExtractionResult:
        import asyncio

        loop = asyncio.get_running_loop()
        try:
            return await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    self._extract_sync,
                    path,
                    document_kind,
                    max_chars,
                ),
                timeout=self.settings.index_extractor_timeout_seconds,
            )
        except asyncio.TimeoutError:
            return finalize_result(
                ExtractionResult(
                    status=ExtractionStatus.TIMED_OUT,
                    document_kind=document_kind,
                    error_message=(
                        f"extractor exceeded "
                        f"{self.settings.index_extractor_timeout_seconds}s"
                    ),
                )
            )
        except Exception as exc:
            logger.exception("attachment.extractor_unexpected_error")
            return finalize_result(
                ExtractionResult(
                    status=ExtractionStatus.ERROR,
                    document_kind=document_kind,
                    error_message=f"{type(exc).__name__}: {str(exc)[:300]}",
                )
            )

    def _extract_sync(
        self,
        path: Path,
        document_kind: str,
        max_chars: int,
    ) -> ExtractionResult:
        return self.extractor_registry.extract(
            path,
            document_kind,
            max_chars=max_chars,
            max_size_bytes=self.settings.attachment_max_bytes,
        )

    # ------------------------------------------------------------------
    # Directory layout
    # ------------------------------------------------------------------

    def _provider_dest_dir(self, *, provider: str, account_key: str) -> Path:
        safe_account = self._sanitize_account_key(account_key)
        base = self.settings.attachments_dir / provider / safe_account
        base.mkdir(parents=True, exist_ok=True)
        return base

    @staticmethod
    def _sanitize_account_key(account_key: str) -> str:
        """Return a filesystem-safe, stable, non-reversible hash.

        Using a hash instead of the raw account key avoids leaking the
        identifier (email or subject id) into the file path, which could
        end up in logs or error messages. The hash is stable so the same
        account always maps to the same directory.
        """
        cleaned = _BAD_PATH_COMPONENT_CHARS.sub("_", account_key or "").strip()
        if not cleaned:
            cleaned = "unknown"
        digest = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:_ACCOUNT_KEY_MAX_LEN]
        return f"acct_{digest}"

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    async def purge(self, *, older_than_seconds: int = 86_400) -> int:
        """Delete attachments older than ``older_than_seconds`` on disk.

        The cache is cleared entirely; subsequent fetches re-extract.
        Returns the number of files removed.
        """
        import asyncio
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(60, older_than_seconds))
        removed = 0
        base = self.settings.attachments_dir
        if not base.exists():
            self._cache.clear()
            return 0

        def _scan() -> int:
            count = 0
            for path in base.rglob("*"):
                if not path.is_file():
                    continue
                try:
                    mtime = datetime.fromtimestamp(
                        path.stat().st_mtime, tz=timezone.utc
                    )
                except OSError:
                    continue
                if mtime < cutoff:
                    try:
                        path.unlink()
                        count += 1
                    except OSError:
                        continue
            return count

        removed = await asyncio.to_thread(_scan)
        self._cache.clear()
        logger.info(
            "attachment.purged",
            extra={"removed": removed, "older_than_seconds": older_than_seconds},
        )
        return removed

    def clear_cache(self) -> None:
        """Drop the in-memory dedupe cache (test hooks, manual reset)."""
        self._cache.clear()


# --- Factory helper for the app lifespan ---------------------------


def build_attachment_service(
    *,
    settings: Settings,
    extractor_registry: ExtractorRegistry,
    integration_registry: IntegrationRegistry,
) -> AttachmentService:
    return AttachmentService(
        settings=settings,
        extractor_registry=extractor_registry,
        integration_registry=integration_registry,
    )