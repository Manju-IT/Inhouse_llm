import { useMutation } from "@tanstack/react-query";
import { apiClient } from "../api/client";
import { Button } from "../components/primitives/Button";
import { notify } from "../lib/notify";
import { useHealth } from "../api/queries";
import { Badge } from "../components/primitives/Badge";
import { Card } from "../components/primitives/Card";
import { Eye, Monitor, ScanText } from "lucide-react";

export default function ComputerPage() {
  const health = useHealth();
  const data = health.data;
  const online = !!data && !health.isError;
  const desktop = online && data.desktop_enabled && data.desktop_manager_initialized;
  const ocr = desktop && data.desktop_ocr_available;
  const visual = desktop && data.desktop_visual_actions_available;
  const helpers = desktop && data.desktop_helpers_available;
  const openProbe = useMutation({mutationFn: apiClient.openDesktopProbe, onSuccess: r => notify.success(r.message), onError: e => notify.error(e.message)});
  const openCompanion = useMutation({mutationFn: apiClient.openDesktopCompanion, onSuccess: r => notify.success(r.message), onError: e => notify.error(e.message)});
  const ocrDiagnostic = useMutation({mutationFn: apiClient.runDesktopOcrDiagnostic, onError: e => notify.error(e.message)});


  return (
    <div className="max-w-3xl mx-auto p-4 space-y-5">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">Computer Control</h1>
        <p className="text-sm text-fg-muted">Inspect Windows controls, read visible text and approve semantic actions locally.</p>
      </header>
      <Card className="space-y-3">
        <div className="flex items-center gap-3">
          <Monitor size={22} className="text-fg-muted" />
          <div className="flex-1">
            <h2 className="font-semibold text-sm">Desktop runtime</h2>
            <p className="text-xs text-fg-muted">Window discovery, verified foreground handoff, UI Automation</p>
          </div>
          <Badge tone={desktop ? "success" : "warning"}>{desktop ? "Enabled" : online ? "Unavailable" : "Backend offline"}</Badge>
        </div>
        {desktop && <p className="text-xs text-fg-muted">Backend and frontend run independently. No launcher scripts or companion are required. If Windows declines focus, select the target from the taskbar.</p>}
        {online && !desktop && <p className="text-sm">Enable <code>PERSONALOS_ENABLE_DESKTOP_AUTOMATION=true</code> in backend/.env and restart.</p>}
      </Card>
      <Card className="space-y-3">
        <div className="flex items-center gap-3">
          <ScanText size={22} className="text-fg-muted" />
          <div className="flex-1">
            <h2 className="font-semibold text-sm">Local screen OCR</h2>
            <p className="text-xs text-fg-muted">Tesseract · CPU · no cloud or new LLM</p>
          </div>
          <Badge tone={ocr ? "success" : "warning"}>{ocr ? "Detected" : "Not ready"}</Badge>
        </div>
        {ocr ? <p className="text-sm">Language: <code>{data.desktop_ocr_language}</code>. Accessibility fallback: {data.desktop_ocr_auto_fallback ? "On" : "Off"}. Run the diagnostic to verify the installed language and engine.</p> :
          <p className="text-sm">{data?.desktop_ocr_reason ?? "Start the updated backend to check availability."}</p>}
        <div className="border border-border rounded p-3 space-y-2">
          <Button size="sm" disabled={!desktop} loading={ocrDiagnostic.isPending} onClick={() => ocrDiagnostic.mutate()}>Test local OCR</Button>
          <p className="text-xs text-fg-muted">Recognizes a bundled synthetic image, not your desktop. No scripts.</p>
          {ocrDiagnostic.data && <div className="space-y-2">
            <Badge tone={ocrDiagnostic.data.passed ? "success" : "warning"}>{ocrDiagnostic.data.passed ? "Passed" : "Failed"}</Badge>
            <p className="text-sm">{ocrDiagnostic.data.message}</p>
            {ocrDiagnostic.data.text && <pre className="text-xs whitespace-pre-wrap border border-border p-2 rounded">{ocrDiagnostic.data.text}</pre>}
          </div>}
        </div>
      </Card>
      <Card className="space-y-2">
        <h2 className="text-sm font-semibold">Semantic control actions</h2>
        <p className="text-sm">List visible accessible labels, then request an exact control action. The agent previews one matching control and supported action, asks for approval, rechecks its identity, and reports verified state or an uncertain outcome.</p>
        <p className="text-xs text-fg-muted">Supported: click, select, expand, collapse, set a named text field. UI Automation first; visual fallback for plain clicks only. No automatic replay.</p>
      </Card>
      <Card className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">Visual label actions</h2>
          <Badge tone={visual ? "success" : "warning"}>{visual ? "Ready" : "Not ready"}</Badge>
        </div>
        <p className="text-sm">{visual ? "Detect one exact high-confidence OCR label, preview its position, then approve a single pointer click. The agent rechecks the window, visible pixels, and click ownership first." : data?.desktop_visual_actions_reason ?? "Connect to the updated backend."}</p>
        <p className="text-xs text-fg-muted">Visual text may not be a button. No icon guessing, coordinates from the model, or automatic replay. Screen change alone is not proof of success.</p>
      </Card>
      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">Built-in desktop diagnostics</h2>
        <p className="text-sm">Open the harmless visual test window directly from this page, or use the exact Agent objective below. The backend starts it on demand.</p>
        <div className="flex flex-wrap gap-2">
          <Button disabled={!helpers} loading={openProbe.isPending} onClick={() => openProbe.mutate()}>Open visual test window</Button>
          <Button disabled={!helpers} loading={openCompanion.isPending} onClick={() => openCompanion.mutate()}>Open optional companion</Button>
        </div>
        {!helpers && <p className="text-xs text-fg-muted">{data?.desktop_helpers_reason ?? "Connect to the updated backend."}</p>}
        <div className="border border-border rounded p-2 text-sm select-all">Switch to PersonalOS Visual Probe and visually click "Run Probe".</div>
        <p className="text-xs text-fg-muted">The test window increments its own counter only after an approved click. The optional companion can assist when Windows refuses foreground activation.</p>
      </Card>
      <Card className="space-y-3">
        <div className="flex items-center gap-2"><Eye size={18}/><h2 className="text-sm font-semibold">Try in Assistant → Agent</h2></div>
        <div className="space-y-2 text-sm">
          {["Open Notepad and read its text.", "Open Notepad and read its text using OCR.", "Switch to Paint and OCR its window.", "Open Calculator and list controls.", 'Open Notepad and click "File".', 'Open Notepad and visually click "File".', "Scan the active window."].map(instruction =>
            <div key={instruction} className="border border-border rounded p-2 select-all">{instruction}</div>)}
        </div>
        <p className="text-xs text-fg-muted">The target must be foreground. Small stable overlays can be masked; substantially covered or changed windows are rejected. OCR boxes are observations, not clickable controls. Recognition may be incomplete or wrong. Recognized text stays in local task history; screenshots are not stored by OCR. Avoid sensitive visible content.</p>
      </Card>
    </div>
  );
}
