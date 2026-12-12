import { Plus, X } from "lucide-react";
import { useState } from "react";
import type { TabInfo } from "../../api/types";
import { Badge } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { Card } from "../primitives/Card";
import { Input } from "../primitives/Input";

interface Props {
    tabs: TabInfo[];
    activeTabId: string | null;
    onSwitch: (tabId: string) => void;
    onClose: (tabId: string) => void;
    onOpen: (url: string | null) => void;
    isSwitching: boolean;
    isClosing: boolean;
    isOpening: boolean;
}

export function TabList({
    tabs, activeTabId, onSwitch, onClose, onOpen,
    isSwitching, isClosing, isOpening,
}: Props) {
    const [newTabUrl, setNewTabUrl] = useState("");

    const submit = () => {
        const trimmed = newTabUrl.trim();
        if (trimmed) {
            try {
                const parsed = new URL(trimmed);
                if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
                    return;
                }
            } catch {
                return;
            }
        }
        onOpen(trimmed || null);
        setNewTabUrl("");
    };

    return (
        <Card className="space-y-2">
            <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold">Tabs</h2>
                <span className="text-xs text-fg-muted">{tabs.length} open</span>
            </div>
            <div className="space-y-1">
                {tabs.length === 0 ? (
                    <p className="text-xs text-fg-muted">No tabs open.</p>
                ) : null}
                {tabs.map((tab) => (
                    <div
                        key={tab.tab_id}
                        className={`flex items-center gap-2 px-2 py-1.5 rounded border ${tab.tab_id === activeTabId
                                ? "border-accent bg-accent/10"
                                : "border-border bg-surface"
                            }`}
                    >
                        <button
                            onClick={() => onSwitch(tab.tab_id)}
                            disabled={tab.tab_id === activeTabId || isSwitching}
                            className="flex-1 min-w-0 text-left"
                        >
                            <div className="flex items-center gap-2">
                                <span className="text-xs font-mono text-fg-muted">{tab.tab_id}</span>
                                {tab.is_active ? <Badge tone="info">active</Badge> : null}
                                <Badge tone={tab.state === "error" ? "danger" : "neutral"}>
                                    {tab.state}
                                </Badge>
                            </div>
                            <div className="text-xs truncate">{tab.title || tab.url || "(empty)"}</div>
                        </button>
                        <button
                            onClick={() => onClose(tab.tab_id)}
                            disabled={isClosing}
                            className="text-fg-muted hover:text-danger px-1"
                            aria-label="Close tab"
                            title="Close tab"
                        >
                            <X size={14} />
                        </button>
                    </div>
                ))}
            </div>
            <div className="flex gap-2 pt-2 border-t border-border">
                <Input
                    value={newTabUrl}
                    onChange={(e) => setNewTabUrl(e.target.value)}
                    onKeyDown={(e) => { if (e.key === "Enter") submit(); }}
                    placeholder="https://example.com (optional)"
                />
                <Button
                    size="sm"
                    variant="primary"
                    onClick={submit}
                    loading={isOpening}
                >
                    <Plus size={12} /> Open
                </Button>
            </div>
        </Card>
    );
}                                                                               