import { UnavailableState } from "../components/primitives/UnavailableState";

export default function BrowserPage() {
  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Browser Sessions</h1>
        <p className="text-sm text-fg-muted">
          Persistent Playwright profiles for structured browser automation.
        </p>
      </header>
      <UnavailableState
        title="Browser automation"
        phase="Available in Phase 5 (browser automation)"
        body="Playwright profiles, session management, and structured element discovery will arrive in Phase 5. Feature flag: PERSONALOS_ENABLE_BROWSER_AUTOMATION."
      />
    </div>
  );
}