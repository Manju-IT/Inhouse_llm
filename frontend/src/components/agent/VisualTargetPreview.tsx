import { Badge } from "../primitives/Badge";

export function getVisualProposal(args: unknown): Record<string, unknown> | null {
  if (args === null || typeof args !== "object") return null;
  const candidate = (args as Record<string, unknown>).proposal;
  if (!candidate || typeof candidate !== "object") return null;
  const proposal = candidate as Record<string, unknown>;
  return proposal.method === "visual_click" ? proposal : null;
}

function bounds(value: unknown, size: number): number[] | null {
  return Array.isArray(value) && value.length === size && value.every(v => typeof v === "number" && Number.isFinite(v)) ? value : null;
}

/** Coordinates are a schematic only; no screen images are persisted. */
export function VisualTargetPreview({proposal}: {proposal: Record<string, unknown>}) {
  const frame = bounds(proposal.window_bounds, 4);
  const label = bounds(proposal.label_bounds, 4);
  const point = bounds(proposal.point, 2);
  const width = frame ? frame[2] - frame[0] : 0;
  const height = frame ? frame[3] - frame[1] : 0;
  const valid = frame && label && point && width > 0 && height > 0 &&
    label[0] >= 0 && label[1] >= 0 && label[2] <= width && label[3] <= height &&
    label[2] > label[0] && label[3] > label[1];
  return <div className="border border-warning/40 bg-surface rounded-lg p-3 space-y-2">
    <div className="flex flex-wrap items-center gap-2"><Badge tone="warning">Visual pointer · approval required</Badge>
      {typeof proposal.confidence === "number" && <span className="text-xs text-fg-muted">Min OCR confidence {proposal.confidence.toFixed(1)}%</span>}
    </div>
    <p className="text-sm font-semibold">Click “{String(proposal.control_name ?? "")}”</p>
    <p className="text-xs break-all text-fg-muted">Window: {String(proposal.window_title ?? "")}</p>
    {valid && <div className="mx-auto w-full max-w-xs">
      <div className="relative border border-border bg-surface-muted rounded overflow-hidden" style={{ aspectRatio: `${width} / ${height}`, maxHeight: 180 }}>
        <div className="absolute bg-warning/30 border border-warning rounded-sm" style={{
          left: `${label[0]/width*100}%`, top: `${label[1]/height*100}%`,
          width: `${(label[2]-label[0])/width*100}%`, height: `${(label[3]-label[1])/height*100}%`
        }}/>
        <div className="absolute rounded-full border-2 border-warning bg-surface h-3 w-3 -translate-x-1/2 -translate-y-1/2"
          style={{left: `${(point[0]-frame[0])/width*100}%`, top: `${(point[1]-frame[1])/height*100}%`}}/>
      </div>
      <p className="mt-1 text-[11px] text-fg-muted text-center">Position diagram, not a screenshot · screen point ({point.join(", ")})</p>
    </div>}
    {typeof proposal.masked_fraction === "number" && proposal.masked_fraction > 0 && <p className="text-xs text-fg-muted">{(proposal.masked_fraction*100).toFixed(1)}% of the capture was masked outside the target.</p>}
    <p className="text-xs text-fg-muted">OCR identifies text, not button behavior. Only approve if this exact visual target and its possible side effects are intended. The agent will recheck the target after approval.</p>
  </div>;
}
