import { Download, ExternalLink } from "lucide-react";
import type { DownloadRecord } from "../../api/types";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { Card } from "../primitives/Card";
import { EmptyState } from "../primitives/EmptyState";
import { Spinner } from "../primitives/Spinner";

function statusTone(status: DownloadRecord["status"]): BadgeTone {
    switch (status) {
        case "saved": return "success";
        case "denied":
        case "failed": return "danger";
        case "approved": return "info";
        case "pending": return "warning";
        default: return "neutral";
    }
}

function humanSize(bytes: number | null): string {
    if (bytes == null) return "?";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

interface Props {
    items: DownloadRecord[] | undefined;
    isLoading: boolean;
    isError: boolean;
    errorMessage?: string;
    onOpen: (downloadId: string) => void;
    isOpening: boolean;
    openingId?: string | null;
}

export function DownloadList({
    items, isLoading, isError, errorMessage, onOpen, isOpening, openingId,
}: Props) {
    return (
        <Card className="space-y-2">
            <h2 className="text-sm font-semibold">Downloads</h2>
            {isLoading ? <Spinner /> : null}
            {isError ? (
                <p className="text-sm text-danger">
                    {errorMessage ?? "Failed to load downloads."}
                </p>
            ) : null}
            {!isLoading && !isError && (!items || items.length === 0) ? (
                <EmptyState
                    title="No downloads yet"
                    body="Files downloaded from the browser session will appear here."
                />
            ) : null}
            <div className="space-y-1">
                {items?.map((item) => (
                    <div
                        key={item.download_id}
                        className="border border-border rounded p-2 text-xs space-y-1"
                    >
                        <div className="flex items-center gap-2 flex-wrap">
                            <Download size={12} className="text-fg-muted" />
                            <span className="flex-1 min-w-0 truncate font-medium">
                                {item.suggested_filename}
                            </span>
                            <Badge tone={statusTone(item.status)}>{item.status}</Badge>
                            <span className="text-fg-muted">{humanSize(item.size_bytes)}</span>
                        </div>
                        {item.saved_path ? (
                            <div className="text-fg-muted font-mono break-all">
                                {item.saved_path}
                            </div>
                        ) : null}
                        {item.error_message ? (
                            <div className="text-danger">{item.error_message}</div>
                        ) : null}
                        <div className="flex items-center gap-2">
                            {item.status === "saved" ? (
                                <Button
                                    size="sm"
                                    variant="secondary"
                                    onClick={() => onOpen(item.download_id)}
                                    loading={isOpening && openingId === item.download_id}
                                >
                                    <ExternalLink size={12} /> Open
                                </Button>
                            ) : null}
                        </div>
                    </div>
                ))}
            </div>
        </Card>
    );
}