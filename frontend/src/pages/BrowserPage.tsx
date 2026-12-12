import { useEffect, useState } from "react";
import {
  AlertTriangle, Camera, Globe, Play, RefreshCw, ShieldAlert,
} from "lucide-react";
import {
  useBrowserAvailability,
  useBrowserBack,
  useBrowserClick,
  useBrowserDownloads,
  useBrowserFill,
  useBrowserForward,
  useBrowserNavigate,
  useBrowserObserve,
  useBrowserRefresh,
  useBrowserScreenshot,
  useBrowserSessions,
  useBrowserTabs,
  useCloseBrowser,
  useCloseBrowserTab,
  useOpenBrowserDownload,
  useOpenBrowserTab,
  useSwitchBrowserTab,
} from "../api/queries";
import { DownloadList } from "../components/browser/DownloadList";
import { LaunchDialog } from "../components/browser/LaunchDialog";
import { PagePreview } from "../components/browser/PagePreview";
import { SessionCard } from "../components/browser/SessionCard";
import { TabList } from "../components/browser/TabList";
import { Badge } from "../components/primitives/Badge";
import { Button } from "../components/primitives/Button";
import { Card } from "../components/primitives/Card";
import { EmptyState } from "../components/primitives/EmptyState";
import { Input } from "../components/primitives/Input";
import { Spinner } from "../components/primitives/Spinner";
import { notify } from "../lib/notify";
import type { ActionResult, PageObservation } from "../api/types";

export default function BrowserPage() {
  const availability = useBrowserAvailability();
  const sessions = useBrowserSessions();
  const tabsQuery = useBrowserTabs();

  const launchDialogDefaultHeadless = availability.data?.headless_default ?? false;
  const launchDialogDefaultChannel = availability.data?.channel ?? null;

  const closeBrowser = useCloseBrowser();
  const closeTab = useCloseBrowserTab();
  const switchTab = useSwitchBrowserTab();
  const openTab = useOpenBrowserTab();
  const navigate = useBrowserNavigate();
  const back = useBrowserBack();
  const forward = useBrowserForward();
  const refresh = useBrowserRefresh();
  const observe = useBrowserObserve();
  const click = useBrowserClick();
  const fill = useBrowserFill();
  const screenshot = useBrowserScreenshot();
  const downloadsQuery = useBrowserDownloads();
  const openDownload = useOpenBrowserDownload();

  const [launchOpen, setLaunchOpen] = useState(false);
  const [currentObservation, setCurrentObservation] = useState<PageObservation | null>(null);
  const [navigateInput, setNavigateInput] = useState("");
  const [screenshotUrl, setScreenshotUrl] = useState<string | null>(null);
  const [openingDownloadId, setOpeningDownloadId] = useState<string | null>(null);

  const liveSession = sessions.data?.items.find((s) => s.is_live) ?? null;
  const tabs = tabsQuery.data?.items ?? [];
  const activeTabId = tabsQuery.data?.active_tab_id ?? null;
  const activeTab = tabs.find((t) => t.tab_id === activeTabId) ?? null;

  // Reset local observation when the active tab changes (backend does not
  // return one automatically on switch).
  useEffect(() => {
    setCurrentObservation(null);
    setNavigateInput(activeTab?.url ?? "");
  }, [activeTabId]);

  const applyActionResult = (result: ActionResult) => {
    if (result.ok) {
      if (result.observation) {
        setCurrentObservation(result.observation);
      } else {
        // The action succeeded but re-observation failed; force a manual
        // observe. This is honest.
        setCurrentObservation(null);
        notify.warning(
          "Action succeeded, but the page could not be re-observed. Click Observe to continue.",
        );
      }
    } else {
      notify.error(
        `${result.error_code ?? "error"}: ${result.message}`,
      );
    }
  };

  const handleObserve = async () => {
    if (!activeTabId) return;
    try {
      const result = await observe.mutateAsync(activeTabId);
      setCurrentObservation(result.observation);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Observe failed.");
    }
  };

  const handleNavigate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTabId || !navigateInput.trim()) return;
    try {
      const result = await navigate.mutateAsync({
        tab_id: activeTabId,
        url: navigateInput.trim(),
      });
      applyActionResult(result);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Navigate failed.");
    }
  };

  const handleClick = async (elementIndex: number) => {
    if (!activeTabId || !currentObservation) return;
    try {
      const result = await click.mutateAsync({
        tab_id: activeTabId,
        observation_id: currentObservation.observation_id,
        element_index: elementIndex,
      });
      applyActionResult(result);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Click failed.");
    }
  };

  const handleFill = async (elementIndex: number, value: string) => {
    if (!activeTabId || !currentObservation) return;
    try {
      const result = await fill.mutateAsync({
        tab_id: activeTabId,
        observation_id: currentObservation.observation_id,
        element_index: elementIndex,
        value,
      });
      applyActionResult(result);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Fill failed.");
    }
  };

  const handleScreenshot = async () => {
    if (!activeTabId) return;
    try {
      const result = await screenshot.mutateAsync({ tabId: activeTabId });
      const dataUrl = `data:${result.mime};base64,${result.data_base64}`;
      setScreenshotUrl(dataUrl);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Screenshot failed.");
    }
  };

  const handleBack = async () => {
    if (!activeTabId) return;
    try {
      const result = await back.mutateAsync(activeTabId);
      applyActionResult(result);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Back failed.");
    }
  };

  const handleForward = async () => {
    if (!activeTabId) return;
    try {
      const result = await forward.mutateAsync(activeTabId);
      applyActionResult(result);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Forward failed.");
    }
  };

  const handleRefresh = async () => {
    if (!activeTabId) return;
    try {
      const result = await refresh.mutateAsync(activeTabId);
      applyActionResult(result);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Refresh failed.");
    }
  };

  const handleCloseBrowser = async () => {
    if (!window.confirm("Close the browser session?")) return;
    try {
      await closeBrowser.mutateAsync();
      setCurrentObservation(null);
      setScreenshotUrl(null);
      notify.success("Browser closed.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Close failed.");
    }
  };

  const handleSwitchTab = async (tabId: string) => {
    try {
      await switchTab.mutateAsync(tabId);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Switch failed.");
    }
  };

  const handleCloseTab = async (tabId: string) => {
    try {
      await closeTab.mutateAsync(tabId);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Close tab failed.");
    }
  };

  const handleOpenTab = async (url: string | null) => {
    try {
      await openTab.mutateAsync(url);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Open tab failed.");
    }
  };

  const handleOpenDownload = async (downloadId: string) => {
    setOpeningDownloadId(downloadId);
    try {
      await openDownload.mutateAsync(downloadId);
      notify.success("Opened download.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to open.");
    } finally {
      setOpeningDownloadId(null);
    }
  };

  const isActing =
    click.isPending || fill.isPending || back.isPending ||
    forward.isPending || refresh.isPending;

  // --- Unavailable / feature-off states --------------------------------

  const featureFlagOff =
    availability.isError &&
    availability.error instanceof Error &&
    availability.error.message.includes("disabled");

  if (availability.isLoading) {
    return (
      <div className="max-w-4xl mx-auto space-y-4">
        <header>
          <h1 className="text-xl font-semibold">Browser Sessions</h1>
        </header>
        <Spinner label="Checking browser availability…" />
      </div>
    );
  }

  if (featureFlagOff || availability.data?.available === false) {
    const reason = availability.data?.reason
      ?? (availability.error instanceof Error ? availability.error.message : null)
      ?? "Browser automation is unavailable.";
    return (
      <div className="max-w-4xl mx-auto space-y-4">
        <header>
          <h1 className="text-xl font-semibold">Browser Sessions</h1>
          <p className="text-sm text-fg-muted">
            Playwright-based browser automation with a dedicated persistent profile.
          </p>
        </header>
        <Card className="border-warning/40 bg-warning/5 space-y-2">
          <div className="flex items-center gap-2">
            <AlertTriangle size={16} className="text-warning" />
            <h2 className="font-semibold">Browser automation unavailable</h2>
          </div>
          <p className="text-sm text-fg-muted">{reason}</p>
          <p className="text-xs text-fg-muted">
            To enable it:
          </p>
          <ol className="text-xs text-fg-muted list-decimal pl-5 space-y-0.5">
            <li>Set <code className="font-mono">PERSONALOS_ENABLE_BROWSER_AUTOMATION=true</code> in <code className="font-mono">backend/.env</code>.</li>
            <li>Install Playwright: <code className="font-mono">pip install -r backend/requirements.txt</code>.</li>
            <li>Download the Chromium binary: <code className="font-mono">python -m playwright install chromium</code>.</li>
            <li>Restart the backend.</li>
          </ol>
        </Card>
      </div>
    );
  }

  // --- No session running ----------------------------------------------

  if (!liveSession) {
    return (
      <div className="max-w-4xl mx-auto space-y-4">
        <header>
          <h1 className="text-xl font-semibold">Browser Sessions</h1>
          <p className="text-sm text-fg-muted">
            Playwright-based browser automation with a dedicated persistent
            profile. One session at a time. Visible by default so you can log in.
          </p>
        </header>
        <Card className="space-y-3">
          <div className="flex items-center gap-2">
            <Globe size={16} className="text-accent" />
            <h2 className="font-semibold">No session running</h2>
            {availability.data?.browser_version ? (
              <Badge tone="info">v{availability.data.browser_version}</Badge>
            ) : null}
          </div>
          <p className="text-sm text-fg-muted">
            Launch a browser to navigate sites, observe pages, click and type.
            The agent will use the same session for automation tasks.
          </p>
          <div>
            <Button
              variant="primary"
              onClick={() => setLaunchOpen(true)}
            >
              <Play size={14} /> Launch browser
            </Button>
          </div>
        </Card>

        <Card>
          <h2 className="text-sm font-semibold mb-2">Recent sessions</h2>
          {sessions.isLoading ? <Spinner /> : null}
          {sessions.isError ? (
            <p className="text-sm text-danger">
              {sessions.error instanceof Error
                ? sessions.error.message
                : "Failed to load sessions."}
            </p>
          ) : null}
          {sessions.data?.items.length === 0 ? (
            <EmptyState
              title="No past sessions"
              body="Launch your first browser session above."
            />
          ) : null}
          <div className="space-y-2">
            {sessions.data?.items.map((session) => (
              <SessionCard
                key={session.public_id}
                session={session}
                onClose={handleCloseBrowser}
                isClosing={closeBrowser.isPending}
                onRefresh={() => sessions.refetch()}
                isRefreshing={sessions.isFetching}
              />
            ))}
          </div>
        </Card>

        <LaunchDialog
          open={launchOpen}
          onClose={() => setLaunchOpen(false)}
          defaultHeadless={launchDialogDefaultHeadless}
          defaultChannel={launchDialogDefaultChannel}
        />
      </div>
    );
  }

  // --- Session running -------------------------------------------------

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Browser Sessions</h1>
        <p className="text-sm text-fg-muted">
          Session live. Use the tabs, navigation bar and element actions below.
          The agent uses the same session for automation tasks.
        </p>
      </header>

      <SessionCard
        session={liveSession}
        onClose={handleCloseBrowser}
        isClosing={closeBrowser.isPending}
        onRefresh={() => { tabsQuery.refetch(); sessions.refetch(); }}
        isRefreshing={tabsQuery.isFetching}
      />

      <TabList
        tabs={tabs}
        activeTabId={activeTabId}
        onSwitch={handleSwitchTab}
        onClose={handleCloseTab}
        onOpen={handleOpenTab}
        isSwitching={switchTab.isPending}
        isClosing={closeTab.isPending}
        isOpening={openTab.isPending}
      />

      {activeTab ? (
        <>
          <Card className="space-y-2">
            <form onSubmit={handleNavigate} className="flex gap-2">
              <Button
                size="sm"
                variant="ghost"
                type="button"
                onClick={handleBack}
                loading={back.isPending}
                title="Back"
              >
                ←
              </Button>
              <Button
                size="sm"
                variant="ghost"
                type="button"
                onClick={handleForward}
                loading={forward.isPending}
                title="Forward"
              >
                →
              </Button>
              <Button
                size="sm"
                variant="ghost"
                type="button"
                onClick={handleRefresh}
                loading={refresh.isPending}
                title="Refresh"
              >
                <RefreshCw size={12} />
              </Button>
              <Input
                value={navigateInput}
                onChange={(e) => setNavigateInput(e.target.value)}
                placeholder="https://example.com"
              />
              <Button
                type="submit"
                variant="primary"
                loading={navigate.isPending}
                disabled={!navigateInput.trim()}
              >
                Go
              </Button>
            </form>
          </Card>

          <PagePreview
            observation={currentObservation}
            isLoading={false}
            onObserve={handleObserve}
            isObserving={observe.isPending}
            onClickElement={handleClick}
            onFillElement={handleFill}
            isActing={isActing}
          />

          <Card className="space-y-2">
            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="secondary"
                onClick={handleScreenshot}
                loading={screenshot.isPending}
              >
                <Camera size={12} /> Screenshot
              </Button>
              {screenshot.data ? (
                <span className="text-xs text-fg-muted">
                  {screenshot.data.size_bytes} bytes
                  {screenshot.data.truncated ? " (truncated)" : ""}
                </span>
              ) : null}
            </div>
            {screenshotUrl ? (
              <div className="border border-border rounded overflow-auto max-h-96">
                <img src={screenshotUrl} alt="Screenshot" className="max-w-full" />
              </div>
            ) : null}
          </Card>
        </>
      ) : (
        <Card>
          <p className="text-sm text-fg-muted">
            No active tab. Open a tab above.
          </p>
        </Card>
      )}

      <DownloadList
        items={downloadsQuery.data?.items}
        isLoading={downloadsQuery.isLoading}
        isError={downloadsQuery.isError}
        errorMessage={
          downloadsQuery.error instanceof Error
            ? downloadsQuery.error.message
            : undefined
        }
        onOpen={handleOpenDownload}
        isOpening={openDownload.isPending}
        openingId={openingDownloadId}
      />

      <Card className="text-xs text-fg-muted space-y-1">
        <div className="flex items-center gap-1">
          <ShieldAlert size={12} /> Safety
        </div>
        <p>
          Only http and https URLs are permitted. Downloads are sandboxed to
          the app's downloads directory; opening them requires approval on
          first use. Login and MFA are handled by you in the visible browser
          window — the agent never sees your credentials.
        </p>
      </Card>

      <LaunchDialog
        open={launchOpen}
        onClose={() => setLaunchOpen(false)}
        defaultHeadless={launchDialogDefaultHeadless}
        defaultChannel={launchDialogDefaultChannel}
      />
    </div>
  );
}