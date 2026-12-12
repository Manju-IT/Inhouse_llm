"""Filesystem discovery and search-root management.

Read endpoints require no token. Search-root CRUD requires the session
token. All paths are validated against ``Settings.approved_roots``; a
search root that does not lie inside an approved root is rejected with
``400 Bad Request``.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..deps import get_db, get_settings_dep, require_session_token
from ...config import Settings
from ...database.models import SearchRoot
from ...database.repositories import SearchRootRepository
from ...errors import NotFoundError
from ...filesystem.drives import list_drives, list_user_folders
from ...filesystem.type_detection import detect_from_path
from ...schemas.filesystem import (
    DirectoryEntryRead,
    DirectoryListingRead,
    DriveRead,
    SearchRootCreate,
    SearchRootList,
    SearchRootRead,
    SearchRootUpdate,
    UserFolderRead,
)
from ...security.paths import PathValidationError, validate_under_roots


router = APIRouter(prefix="/filesystem")


# --- Drives / user folders --------------------------------------------


@router.get("/drives", response_model=list[DriveRead], summary="List drives")
async def get_drives() -> list[DriveRead]:
    return [
        DriveRead(
            path=d.path, label=d.label, filesystem=d.filesystem,
            total_bytes=d.total_bytes, free_bytes=d.free_bytes,
            is_removable=d.is_removable,
        )
        for d in list_drives()
    ]


@router.get(
    "/user-folders",
    response_model=list[UserFolderRead],
    summary="List standard user folders",
)
async def get_user_folders() -> list[UserFolderRead]:
    return [
        UserFolderRead(kind=f.kind, path=str(f.path), exists=f.exists)
        for f in list_user_folders()
    ]


# --- Search roots ------------------------------------------------------


@router.get(
    "/search-roots",
    response_model=SearchRootList,
    summary="List search roots",
)
async def list_search_roots(
    session: AsyncSession = Depends(get_db),
) -> SearchRootList:
    rows = await SearchRootRepository(session).list_all_sorted()
    return SearchRootList(
        items=[SearchRootRead.model_validate(r) for r in rows],
        total=len(rows),
    )


@router.post(
    "/search-roots",
    response_model=SearchRootRead,
    status_code=status.HTTP_201_CREATED,
    summary="Add a search root",
    dependencies=[Depends(require_session_token)],
)
async def create_search_root(
    payload: SearchRootCreate,
    session: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings_dep),
) -> SearchRootRead:
    try:
        resolved = validate_under_roots(
            Path(payload.path),
            settings.approved_roots,
            must_exist=True,
            must_be_dir=True,
        )
    except PathValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message,
        ) from exc

    repo = SearchRootRepository(session)
    existing = await repo.get_by_path(resolved)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Search root already exists.",
        )
    row = SearchRoot(
        path=str(resolved),
        label=payload.label or resolved.name,
        enabled=payload.enabled,
        recursive=payload.recursive,
        follow_symlinks=payload.follow_symlinks,
        include_hidden=payload.include_hidden,
        priority=payload.priority,
        include_extensions=payload.include_extensions,
        exclude_directories=payload.exclude_directories,
        exclude_extensions=payload.exclude_extensions,
        notes=payload.notes,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return SearchRootRead.model_validate(row)


@router.patch(
    "/search-roots/{root_id}",
    response_model=SearchRootRead,
    summary="Update a search root",
    dependencies=[Depends(require_session_token)],
)
async def update_search_root(
    root_id: int,
    payload: SearchRootUpdate,
    session: AsyncSession = Depends(get_db),
) -> SearchRootRead:
    row = await session.get(SearchRoot, root_id)
    if row is None:
        raise NotFoundError(f"Search root not found: {root_id}")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(row, key, value)
    await session.commit()
    await session.refresh(row)
    return SearchRootRead.model_validate(row)

@router.delete(
    "/search-roots/{root_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a search root",
    dependencies=[Depends(require_session_token)],
)
async def delete_search_root(
    root_id: int,
    session: AsyncSession = Depends(get_db),
) -> Response:
    row = await session.get(SearchRoot, root_id)

    if row is None:
        raise NotFoundError(f"Search root not found: {root_id}")

    await session.delete(row)
    await session.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)

# --- Directory browse --------------------------------------------------


class BrowseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4000)
    include_hidden: bool = False
    limit: int = Field(default=200, ge=1, le=1000)


@router.post(
    "/browse",
    response_model=DirectoryListingRead,
    summary="List directory contents under an approved root",
)
async def browse(
    payload: BrowseRequest,
    settings: Settings = Depends(get_settings_dep),
) -> DirectoryListingRead:
    try:
        resolved = validate_under_roots(
            Path(payload.path),
            settings.approved_roots,
            must_exist=True,
            must_be_dir=True,
        )
    except PathValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message,
        ) from exc

    entries: list[DirectoryEntryRead] = []
    truncated = False
    try:
        with os.scandir(resolved) as iterator:
            for entry in iterator:
                if not payload.include_hidden and entry.name.startswith("."):
                    continue
                if len(entries) >= payload.limit:
                    truncated = True
                    break
                try:
                    stat_result = entry.stat(follow_symlinks=False)
                    is_dir = entry.is_dir(follow_symlinks=False)
                    size = None if is_dir else int(stat_result.st_size)
                    modified = datetime.fromtimestamp(
                        stat_result.st_mtime, tz=timezone.utc
                    )
                except OSError:
                    continue
                info = detect_from_path(entry.name) if not is_dir else None
                entries.append(
                    DirectoryEntryRead(
                        name=entry.name,
                        path=str(Path(entry.path)),
                        is_directory=is_dir,
                        size_bytes=size,
                        modified_at=modified,
                        file_kind=info.file_kind if info else None,
                        document_kind=info.document_kind if info else None,
                    )
                )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Permission denied by the operating system.",
        ) from exc

    entries.sort(key=lambda e: (not e.is_directory, e.name.lower()))
    return DirectoryListingRead(
        path=str(resolved), entries=entries, total=len(entries), truncated=truncated,
    )