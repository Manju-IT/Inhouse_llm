"""System information tools.

- ``system.date_time`` — current date/time in ISO + Unix timestamp.
- ``system.info``      — static machine information and disk usage.
- ``registry.list_tools`` — registered tools with availability status.

All three are ``READ_ONLY`` with no external side effects.
"""

from __future__ import annotations

import os
import platform
import shutil
import socket
import sys
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field

from ...database.enums import RiskLevel
from ..base import SideEffectKind, Tool, ToolContext


# --- system.date_time --------------------------------------------------


class DateTimeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    iso: str
    timestamp: float
    timezone: str
    utc_offset: str


class SystemDateTimeTool(Tool):
    id = "system.date_time"
    name = "Current date and time"
    description = "Return the current system date and time as ISO 8601 and Unix timestamp."
    category = "system"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 2.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

    output_schema = DateTimeOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: BaseModel, context: ToolContext
    ) -> DateTimeOutput:
        now = datetime.now(timezone.utc).astimezone()
        return DateTimeOutput(
            iso=now.isoformat(),
            timestamp=now.timestamp(),
            timezone=now.tzname() or "UTC",
            utc_offset=now.strftime("%z"),
        )


# --- system.info -------------------------------------------------------


class SystemInfoOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: str
    platform_release: str
    platform_version: str
    machine: str
    processor: str
    python_version: str
    hostname: str
    cpu_count: int
    memory_total_bytes: int | None = None
    memory_available_bytes: int | None = None
    disk_total_bytes: int | None = None
    disk_free_bytes: int | None = None


class SystemInfoTool(Tool):
    id = "system.info"
    name = "System information"
    description = (
        "Return static machine information: OS, CPU, Python runtime, and "
        "memory/disk usage when available. Memory usage is only available "
        "on Windows (via psutil-free ctypes)."
    )
    category = "system"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 5.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

    output_schema = SystemInfoOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: BaseModel, context: ToolContext
    ) -> SystemInfoOutput:
        memory_total: int | None = None
        memory_available: int | None = None
        if sys.platform == "win32":
            try:
                import ctypes

                class MEMORYSTATUSEX(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]

                stat = MEMORYSTATUSEX()
                stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
                ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
                memory_total = int(stat.ullTotalPhys)
                memory_available = int(stat.ullAvailPhys)
            except Exception:
                memory_total = None
                memory_available = None

        disk_total: int | None = None
        disk_free: int | None = None
        try:
            usage = shutil.disk_usage(str(context.settings.data_dir))
            disk_total = usage.total
            disk_free = usage.free
        except OSError:
            pass

        return SystemInfoOutput(
            platform=platform.system(),
            platform_release=platform.release(),
            platform_version=platform.version(),
            machine=platform.machine(),
            processor=platform.processor(),
            python_version=sys.version.split()[0],
            hostname=socket.gethostname(),
            cpu_count=os.cpu_count() or 1,
            memory_total_bytes=memory_total,
            memory_available_bytes=memory_available,
            disk_total_bytes=disk_total,
            disk_free_bytes=disk_free,
        )


# --- registry.list_tools ----------------------------------------------


class ToolListing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    category: str
    risk: str
    side_effects: str
    available: bool
    unavailable_reason: str | None = None


class ListToolsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tools: list[ToolListing]
    total: int


class ListToolsTool(Tool):
    id = "registry.list_tools"
    name = "List available tools"
    description = (
        "Return the full catalog of registered tools with their risk level, "
        "side-effect class, and current availability. Use this to discover "
        "which tools you can invoke."
    )
    category = "system"
    risk = RiskLevel.READ_ONLY
    side_effects = SideEffectKind.NONE
    timeout_seconds = 10.0

    class input_schema(BaseModel):  # type: ignore[misc]
        model_config = ConfigDict(extra="forbid")

        category: str | None = Field(
            default=None, max_length=64, description="Optional category filter."
        )

    output_schema = ListToolsOutput  # type: ignore[assignment]

    async def execute(  # type: ignore[override]
        self, arguments: "ListToolsTool.input_schema", context: ToolContext
    ) -> ListToolsOutput:
        catalog = context.registry.list_all()
        if arguments.category:
            catalog = [t for t in catalog if t.category == arguments.category]
        listings: list[ToolListing] = []
        for tool_cls in catalog:
            try:
                available, reason = await tool_cls.is_available(context)
            except Exception:
                available, reason = False, "availability check failed"
            listings.append(
                ToolListing(
                    id=tool_cls.id,
                    name=tool_cls.name,
                    description=tool_cls.description,
                    category=tool_cls.category,
                    risk=tool_cls.risk.value,
                    side_effects=tool_cls.side_effects.value,
                    available=available,
                    unavailable_reason=reason,
                )
            )
        return ListToolsOutput(tools=listings, total=len(listings))