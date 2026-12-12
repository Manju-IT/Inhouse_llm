"""User settings API."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, require_session_token
from ...schemas.settings import UserSettingsRead, UserSettingsUpdate
from ...services.settings import SettingsService


router = APIRouter(prefix="/settings")


@router.get("", response_model=UserSettingsRead, summary="Get user settings")
async def get_user_settings(
    session: AsyncSession = Depends(get_db),
) -> UserSettingsRead:
    data = await SettingsService(session).get_all()
    return UserSettingsRead.model_validate(data)


@router.put(
    "",
    response_model=UserSettingsRead,
    summary="Update user settings (partial)",
    dependencies=[Depends(require_session_token)],
)
async def update_user_settings(
    payload: UserSettingsUpdate,
    session: AsyncSession = Depends(get_db),
) -> UserSettingsRead:
    changes = {
        k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None
    }
    data = await SettingsService(session).update(changes)
    await session.commit()
    return UserSettingsRead.model_validate(data)


@router.delete(
    "",
    response_model=UserSettingsRead,
    summary="Reset user settings to defaults",
    dependencies=[Depends(require_session_token)],
)
async def reset_user_settings(
    session: AsyncSession = Depends(get_db),
) -> UserSettingsRead:
    data = await SettingsService(session).reset()
    await session.commit()
    return UserSettingsRead.model_validate(data)