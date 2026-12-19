"""Local Tesseract CLI provider: PNG via stdin, bounded TSV via stdout.

No temporary screenshots, no network, no arbitrary commands or user/model
supplied flags. This does not identify clickable controls or guarantee OCR
accuracy. Pixel boxes are relative to the captured image.
"""
from __future__ import annotations

import csv
import io
import math
import os
import subprocess
import sys
import threading
from dataclasses import dataclass, asdict
from pathlib import Path
from ..config import Settings
from .errors import DesktopActionError

MAX_TSV = 2 * 1024 * 1024
MAX_REGIONS = 160
MAX_WORDS = 1800


@dataclass(frozen=True)
class TextRegion:
    index: int
    text: str
    bounds: tuple[int, int, int, int]  # left, top, right, bottom (image local)
    confidence: float
    minimum_confidence: float | None = None


@dataclass(frozen=True)
class OCRResult:
    text: str
    regions: tuple[TextRegion, ...]
    truncated: bool
    average_confidence: float | None

    def region_dicts(self):
        return [asdict(region) for region in self.regions]


def find_tesseract(settings: Settings) -> str | None:
    configured = settings.desktop_ocr_executable
    if configured is not None:
        # Local config only. Require an exact absolute executable name.
        configured = configured.expanduser()
        if (configured.is_absolute() and configured.name.casefold() in {"tesseract", "tesseract.exe"}
                and configured.is_file()):
            return str(configured)
        return None
    candidates = []
    if sys.platform == "win32":
        for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if os.environ.get(key):
                root = Path(os.environ[key])
                candidates.extend([root / "Tesseract-OCR" / "tesseract.exe",
                                   root / "Programs" / "Tesseract-OCR" / "tesseract.exe"])
    for path in candidates:
        if path.is_file():
            return str(path)
    # Search only absolute PATH entries, never the task's working directory.
    name = "tesseract.exe" if sys.platform == "win32" else "tesseract"
    cwd = Path.cwd().resolve()
    for entry in os.get_exec_path():
        folder = Path(entry.strip('"')).expanduser()
        if not folder.is_absolute() or folder.resolve() == cwd:
            continue
        candidate = folder / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate.resolve())
    return None


def parse_tsv(raw: bytes, width: int, height: int, max_chars: int) -> OCRResult:
    if len(raw) > MAX_TSV:
        raise DesktopActionError("OCR output exceeded its safety limit.", code="ocr_output_limit")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), delimiter="\t", quoting=csv.QUOTE_NONE)
        required = {"level", "page_num", "block_num", "par_num", "line_num", "word_num",
                    "left", "top", "width", "height", "conf", "text"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise ValueError("Missing TSV columns")
        lines: dict[tuple[int, ...], list[tuple[str, tuple[int, int, int, int], float]]] = {}
        count = 0
        limited = False
        for row in reader:
            if row.get("level") != "5":
                continue
            text = (row.get("text") or "").strip()
            if not text:
                continue
            if None in row or any(row.get(k) is None for k in required):
                raise ValueError("Malformed TSV row")
            x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
            conf = float(row["conf"])
            if not math.isfinite(conf) or not 0 <= conf <= 100:
                raise ValueError("Invalid confidence")
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > width or y+h > height:
                limited = True
                continue
            key = tuple(int(row[k]) for k in ("page_num", "block_num", "par_num", "line_num"))
            if count >= MAX_WORDS or (key not in lines and len(lines) >= MAX_REGIONS):
                limited = True
                break
            # Preserve the engine's reading order, not guessed UI intent.
            lines.setdefault(key, []).append((text, (x, y, x+w, y+h), conf))
            count += 1
        regions = []
        chars = 0
        for words in lines.values():
            text = " ".join(w[0] for w in words)
            remaining = max_chars - chars - bool(regions)
            if remaining <= 0:
                limited = True
                break
            if len(text) > remaining:
                text = text[:remaining]
                limited = True
            b = tuple((min if i < 2 else max)(w[1][i] for w in words) for i in range(4))
            confidence = round(sum(w[2] for w in words)/len(words), 1)
            regions.append(TextRegion(len(regions), text, b, confidence, round(min(w[2] for w in words), 1)))
            chars += len(text) + (1 if len(regions) > 1 else 0)
            if chars >= max_chars:
                limited |= len(regions) < len(lines)
                break
        combined = "\n".join(r.text for r in regions)
        avg = round(sum(r.confidence for r in regions)/len(regions), 1) if regions else None
        return OCRResult(combined, tuple(regions), limited, avg)
    except (UnicodeError, ValueError, TypeError, csv.Error) as exc:
        raise DesktopActionError("OCR engine returned malformed result data.", code="ocr_invalid_output") from exc


class OCRService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._busy = threading.Lock()

    def availability(self) -> tuple[bool, str | None]:
        if not self.settings.desktop_ocr_enabled:
            return False, "Local OCR is disabled in backend/.env."
        try:
            found = find_tesseract(self.settings)
        except OSError:
            return False, "Could not inspect the configured OCR executable or PATH."
        if not found:
            return False, "Tesseract executable not found. Install Tesseract OCR or configure PERSONALOS_DESKTOP_OCR_EXECUTABLE."
        return True, None

    def recognize(self, png: bytes, width: int, height: int, max_chars: int, *, layout: str = "sparse") -> OCRResult:
        # Validate basic PNG metadata and bound the workload. Screenshot
        # bytes originate only in MSS or the synthetic diagnostic fixture.
        if (not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) < 33 or png[12:16] != b"IHDR"
                or int.from_bytes(png[16:20], "big") != width
                or int.from_bytes(png[20:24], "big") != height
                or width <= 0 or height <= 0 or width*height > self.settings.desktop_ocr_max_pixels
                or len(png) > self.settings.desktop_screenshot_max_bytes):
            raise DesktopActionError("Invalid or oversized OCR input image.", code="ocr_invalid_image")
        available, reason = self.availability()
        if not available:
            raise DesktopActionError(reason, code="ocr_unavailable")
        exe = find_tesseract(self.settings)
        if exe is None:
            raise DesktopActionError("Tesseract executable no longer exists.", code="ocr_unavailable")
        if not self._busy.acquire(blocking=False):
            raise DesktopActionError("Another OCR operation is still running. Wait before retrying.", code="ocr_busy")
        try:
            env = os.environ.copy()
            # One OCR job on a low-power laptop; avoid excessive OpenMP workers.
            env["OMP_THREAD_LIMIT"] = "2"
            try:
                result = subprocess.run(
                    [exe, "stdin", "stdout", "-l", self.settings.desktop_ocr_language, "--psm", "6" if layout == "block" else "11", "tsv"],
                    input=png, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False,
                    timeout=self.settings.desktop_ocr_timeout_seconds, check=False,
                    env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except subprocess.TimeoutExpired as exc:
                raise DesktopActionError("Local OCR timed out; reduce the window size or increase the OCR timeout.", code="ocr_timeout") from exc
            except OSError as exc:
                raise DesktopActionError("Could not start Tesseract. Check its installation and executable path.", code="ocr_unavailable") from exc
            if result.returncode:
                # No stderr, images, or recognized text in server logs/errors.
                raise DesktopActionError("Tesseract failed. Use Computer Control → Test local OCR and check the configured language data.", code="ocr_engine_failed")
            return parse_tsv(result.stdout, width, height, max_chars)
        finally:
            self._busy.release()
