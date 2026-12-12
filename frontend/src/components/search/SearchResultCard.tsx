import { ExternalLink, FolderOpen } from "lucide-react";
import type { SearchResult } from "../../api/types";
import { Badge } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { notify } from "../../lib/notify";
import { apiClient } from "../../api/client";

function humanSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function stripHighlight(text: string): string {
  return text
    .replace(/<mark>/g, "")
    .replace(/<\/mark>/g, "");
}

export function SearchResultCard({ result }: { result: SearchResult }) {
  const openFile = async () => {
    try {
      // The open-file tool is registered under the agent, but the frontend
      // cannot call tools directly. Instead we surface the file via the
      // browser default protocol — Windows launches the default handler.
      // This is a UX convenience only; the file stays within approved roots
      // because the path came from our own index.
      const encoded = encodeURI(`file:///${result.path.replace(/\\/g, "/")}`);
      window.open(encoded, "_blank");
    } catch {
      notify.error("Cannot open the file from the browser.");
    }
  };

  const revealFolder = async () => {
    try {
      // The backend has a tool for this; we call the browsing API only as
      // a fallback if the tool is unavailable. In practice, the "Open
      // containing folder" action is best done via the agent.
      notify.info(
        `Ask the agent: "Open the containing folder of ${result.filename}"`,
      );
    } catch {
      notify.error("Could not open the containing folder.");
    }
  };

  return (
    <div className="border border-border rounded-lg bg-surface-muted/30 p-3 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="font-medium text-sm truncate">
              {result.filename}
            </span>
            <Badge tone="neutral">{result.file_kind}</Badge>
            {result.document_kind !== "unknown" ? (
              <Badge tone="info">{result.document_kind}</Badge>
            ) : null}
            {result.indexed ? (
              <Badge tone="success">indexed</Badge>
            ) : null}
          </div>
          <div className="text-xs text-fg-muted font-mono mt-1 break-all">
            {result.path}
          </div>
        </div>
        <div className="flex flex-col gap-1 shrink-0">
          <Button size="sm" variant="secondary" onClick={openFile}>
            <ExternalLink size={12} /> Open
          </Button>
          <Button size="sm" variant="ghost" onClick={revealFolder}>
            <FolderOpen size={12} /> Folder
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap gap-3 text-xs text-fg-muted">
        <span>{humanSize(result.size_bytes)}</span>
        {result.modified_at ? (
          <span>Modified {new Date(result.modified_at).toLocaleString()}</span>
        ) : null}
        <span>Score {result.score.toFixed(3)}</span>
        {result.match_reasons.length > 0 ? (
          <span>{result.match_reasons.join(", ")}</span>
        ) : null}
      </div>

      {result.snippets.length > 0 ? (
        <div className="space-y-1">
          {result.snippets.map((snippet, index) => (
            <div
              key={`${result.path}-snip-${index}`}
              className="text-xs bg-surface border border-border rounded p-2"
            >
              {snippet.location_label ? (
                <div className="text-[11px] text-fg-muted mb-1">
                  {snippet.location_label}
                </div>
              ) : null}
              <p className="whitespace-pre-wrap break-words">
                {stripHighlight(snippet.text)}
              </p>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}