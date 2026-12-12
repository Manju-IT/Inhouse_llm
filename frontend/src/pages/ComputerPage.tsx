import { UnavailableState } from "../components/primitives/UnavailableState";

export default function ComputerPage() {
  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Computer Control</h1>
        <p className="text-sm text-fg-muted">
          Window discovery, application launching, UI Automation, and desktop interaction.
        </p>
      </header>
      <UnavailableState
        title="Desktop automation"
        phase="Available in Phase 7 (Windows computer control) and Phase 8 (visual intelligence)"
        body="pywinauto, Windows UI Automation, screenshot capture, and OCR-based control will be added in later phases. Feature flag: PERSONALOS_ENABLE_DESKTOP_AUTOMATION."
      />
    </div>
  );
}