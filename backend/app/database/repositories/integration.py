"""Repositories for integration accounts and OAuth state rows."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update

from .base import BaseRepository
from ..enums import IntegrationStatus
from ..models import IntegrationAccount, IntegrationOAuthState


class IntegrationAccountRepository(BaseRepository[IntegrationAccount]):
    model = IntegrationAccount

    async def list_all(self) -> list[IntegrationAccount]:
        stmt = select(IntegrationAccount).order_by(
            IntegrationAccount.provider.asc(),
            IntegrationAccount.created_at.asc(),
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_provider(self, provider: str) -> list[IntegrationAccount]:
        stmt = (
            select(IntegrationAccount)
            .where(IntegrationAccount.provider == provider)
            .order_by(IntegrationAccount.created_at.asc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_provider_key(
        self, provider: str, account_key: str
    ) -> IntegrationAccount | None:
        stmt = select(IntegrationAccount).where(
            IntegrationAccount.provider == provider,
            IntegrationAccount.account_key == account_key,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert(
        self,
        *,
        provider: str,
        account_key: str,
        display_name: str | None,
        email: str | None,
        avatar_url: str | None,
        auth_kind: str,
        scopes: list[str],
        keyring_service: str,
        keyring_username: str,
        token_expires_at: datetime | None,
        extra: dict | None = None,
    ) -> IntegrationAccount:
        existing = await self.get_by_provider_key(provider, account_key)
        if existing is None:
            row = IntegrationAccount(
                provider=provider,
                account_key=account_key,
                display_name=display_name,
                email=email,
                avatar_url=avatar_url,
                status=IntegrationStatus.CONNECTED.value,
                auth_kind=auth_kind,
                scopes=list(scopes),
                keyring_service=keyring_service,
                keyring_username=keyring_username,
                token_expires_at=token_expires_at,
                last_refresh_at=datetime.now(timezone.utc),
                last_error=None,
                extra=extra or {},
            )
            self.session.add(row)
            await self.session.flush()
            return row
        existing.display_name = display_name or existing.display_name
        existing.email = email or existing.email
        existing.avatar_url = avatar_url or existing.avatar_url
        existing.status = IntegrationStatus.CONNECTED.value
        existing.auth_kind = auth_kind
        existing.scopes = list(scopes)
        existing.keyring_service = keyring_service
        existing.keyring_username = keyring_username
        existing.token_expires_at = token_expires_at
        existing.last_refresh_at = datetime.now(timezone.utc)
        existing.last_error = None
        if extra is not None:
            existing.extra = extra
        await self.session.flush()
        return existing

    async def mark_status(
        self,
        account: IntegrationAccount,
        status: IntegrationStatus,
        *,
        error: str | None = None,
        token_expires_at: datetime | None = None,
    ) -> IntegrationAccount:
        account.status = status.value
        account.last_error = error
        if token_expires_at is not None:
            account.token_expires_at = token_expires_at
        if status == IntegrationStatus.CONNECTED:
            account.last_refresh_at = datetime.now(timezone.utc)
        await self.session.flush()
        return account

    async def delete_by_id(self, account_id: int) -> bool:
        row = await self.session.get(IntegrationAccount, account_id)
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True


class OAuthStateRepository(BaseRepository[IntegrationOAuthState]):
    model = IntegrationOAuthState

    async def create(
        self,
        *,
        provider: str,
        state: str,
        code_verifier: str,
        redirect_uri: str,
        scopes: list[str],
        ttl_seconds: int,
    ) -> IntegrationOAuthState:
        now = datetime.now(timezone.utc)
        row = IntegrationOAuthState(
            provider=provider,
            state=state,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
            scopes=list(scopes),
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def consume(
        self, *, provider: str, state: str
    ) -> IntegrationOAuthState | None:
        """Return the row and mark it consumed; reject expired or reused."""
        # SQLite stores UTC timestamps without tzinfo on reload. Compare in
        # the database, not Python, and claim the state in one atomic UPDATE
        # so two callbacks cannot consume the same authorization.
        now = datetime.now(timezone.utc)
        stmt = (
            update(IntegrationOAuthState)
            .where(
                IntegrationOAuthState.provider == provider,
                IntegrationOAuthState.state == state,
                IntegrationOAuthState.consumed_at.is_(None),
                IntegrationOAuthState.expires_at > now,
            )
            .values(consumed_at=now)
            .returning(IntegrationOAuthState)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def purge_expired(self, older_than_seconds: int = 3600) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(
            seconds=max(60, older_than_seconds)
        )
        stmt = delete(IntegrationOAuthState).where(
            IntegrationOAuthState.expires_at < cutoff
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return int(result.rowcount or 0)