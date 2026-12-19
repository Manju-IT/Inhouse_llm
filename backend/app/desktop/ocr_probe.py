"""Read-only OCR diagnostic shared by the UI and optional direct CLI."""
from pathlib import Path
from ..config import Settings
from .ocr import OCRService, find_tesseract
from .errors import DesktopActionError


def run_probe(settings: Settings, service: OCRService | None = None) -> dict:
    """Recognize a bundled synthetic image, never the user's desktop."""
    service = service or OCRService(settings)
    ok, reason = service.availability()
    if not ok:
        return {"passed": False, "message": reason or "OCR unavailable.", "text": "",
                "regions": 0, "average_confidence": None, "language": settings.desktop_ocr_language}
    fixture = Path(__file__).resolve().parent / "fixtures" / "ocr_probe.png"
    try:
        result = service.recognize(fixture.read_bytes(), 1000, 320, 4000)
    except (DesktopActionError, OSError) as exc:
        return {"passed": False, "message": f"OCR diagnostic failed: {exc}", "text": "",
                "regions": 0, "average_confidence": None, "language": settings.desktop_ocr_language}
    passed = bool(result.regions) and (settings.desktop_ocr_language != "eng" or "LOCAL VISION 12345" in result.text)
    return {
        "passed": passed,
        "message": ("Synthetic OCR test passed. Native desktop capture is a separate check." if passed else
                    "Expected text was not recognized. Check the configured OCR language and engine."),
        "text": result.text, "regions": len(result.regions),
        "average_confidence": result.average_confidence, "language": settings.desktop_ocr_language,
    }


def main() -> int:
    settings = Settings()
    result = run_probe(settings)
    print(f"Tesseract: {find_tesseract(settings)}")
    print(f"Configured language: {settings.desktop_ocr_language}")
    print(result["text"])
    print(f"Regions: {result['regions']}, mean confidence: {result['average_confidence']}")
    print(result["message"])
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
