"""Schemas for filesystem and search-root endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DriveRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    label: str | None = None
    filesystem: str | None = None
    total_bytes: int | None = None
    free_bytes: int | None = None
    is_removable: bool = False


class UserFolderRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    path: str
    exists: bool


class SearchRootRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    label: str | None
    enabled: bool
    recursive: bool
    follow_symlinks: bool
    include_hidden: bool
    priority: int
    include_extensions: list[str] | None
    exclude_directories: list[str] | None
    exclude_extensions: list[str] | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class SearchRootCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=2000)
    label: str | None = Field(default=None, max_length=200)
    enabled: bool = True
    recursive: bool = True
    follow_symlinks: bool = False
    include_hidden: bool = False
    priority: int = 0
    include_extensions: list[str] | None = None
    exclude_directories: list[str] | None = None
    exclude_extensions: list[str] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class SearchRootUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None
    recursive: bool | None = None
    follow_symlinks: bool | None = None
    include_hidden: bool | None = None
    priority: int | None = None
    include_extensions: list[str] | None = None
    exclude_directories: list[str] | None = None
    exclude_extensions: list[str] | None = None
    notes: str | None = Field(default=None, max_length=2000)


class SearchRootList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[SearchRootRead]
    total: int


class DirectoryEntryRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    path: str
    is_directory: bool
    size_bytes: int | None = None
    modified_at: datetime | None = None
    file_kind: str | None = None
    document_kind: str | None = None


class DirectoryListingRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    entries: list[DirectoryEntryRead]
    total: int
    truncated: bool


class FileRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    filename: str
    size_bytes: int
    modified_at: datetime | None
    file_kind: str
    document_kind: str
    language: str | None = None


class DocumentSectionRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location_label: str | None = None
    text: str
    char_start: int
    char_end: int


class DocumentRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    document_kind: str
    extraction_status: str
    truncated: bool = False
    page_count: int | None = None
    sheet_count: int | None = None
    slide_count: int | None = None
    char_count: int = 0
    word_count: int = 0
    sections: list[DocumentSectionRead] = Field(default_factory=list)
    error: str | None = None


class ArchiveEntryRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    size_bytes: int | None = None
    is_directory: bool = False


class ArchiveListingRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    entries: list[ArchiveEntryRead]
    total: int
    truncated: bool
    total_uncompressed_bytes: int


DirectorySortKey = Literal["name", "modified_at", "size_bytes"]