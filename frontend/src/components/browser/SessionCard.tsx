import { ExternalLink, Power, RotateCw } from "lucide-react";
import type { BrowserSession } from "../../api/types";
import { Badge } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { Card } from "../primitives/Card";

interface Props {
    session: BrowserSession;
    onClose: () => void;
    isClosing: boolean;
    onRefresh: () => void;
    isRefreshing?: boolean;
}

export function SessionCard({
    session, onClose, isClosing, onRefresh, isRefreshing,
}: Props) {
    const live = session.is_live;
    return (
        <Card className={`space-y-2 ${live ? "border-accent/40" : ""}`}>
            <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono text-sm">{session.public_id.slice(0, 12)}</span>
                        {live ? (
                            <Badge tone="success">live</Badge>
                        ) : (
                            <Badge tone="neutral">closed</Badge>
                        )}
                        {session.channel ? (
                            <Badge tone="info">{session.channel}</Badge>
                        ) : (
                            <Badge tone="neutral">chromium</Badge>
                        )}
                        {session.headless ? (
                            <Badge tone="warning">headless</Badge>
                        ) : (
                            <Badge tone="success">visible</Badge>
                        )}
                    </div>
                    {session.label ? (
                        <p className="text-sm mt-1">{session.label}</p>
                    ) : null}
                    {session.initial_url ? (
                        <a
                            href={session.initial_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs text-fg-muted font-mono break-all flex items-center gap-1 mt-1 hover:text-accent"
                        >
                            <ExternalLink size={10} />
                            {session.initial_url}
                        </a>
                    ) : null}
                </div>
                <div className="flex gap-1 shrink-0">
                    {live ? (
                        <>
                            <Button
                                size="sm"
                                variant="ghost"
                                onClick={onRefresh}
                                loading={isRefreshing}
                                title="Refresh tabs"
                            >
                                <RotateCw size={12} />
                            </Button>
                            <Button
                                size="sm"
                                variant="danger"
                                onClick={onClose}
                                loading={isClosing}
                            >
                                <Power size={12} /> Close
                            </Button>
                        </>
                    ) : null}
                </div>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs text-fg-muted">
                <div>Started: {new Date(session.started_at).toLocaleString()}</div>
                <div>Active: {new Date(session.last_active_at).toLocaleString()}</div>
                {session.closed_at ? (
                    <div>Closed: {new Date(session.closed_at).toLocaleString()}</div>
                ) : null}
                {session.exit_reason ? (
                    <div>Exit: {session.exit_reason}</div>
                ) : null}
            </div>
        </Card>
    );
}