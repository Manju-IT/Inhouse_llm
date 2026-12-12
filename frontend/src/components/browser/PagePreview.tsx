import { useState } from "react";
import { AlertCircle, ChevronDown, ChevronUp, Eye, Hammer } from "lucide-react";
import type { ElementInfo, PageObservation } from "../../api/types";
import { Badge } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { Card } from "../primitives/Card";

interface Props {
    observation: PageObservation | null;
    isLoading: boolean;
    onObserve: () => void;
    isObserving: boolean;
    onClickElement: (elementIndex: number) => void;
    onFillElement: (elementIndex: number, value: string) => void;
    isActing: boolean;
    onFocusElement?: (element: ElementInfo) => void;
}

function compactRole(role: string): string {
    return role;
}

function ElementRow({
    element,
    onClick,
    onFill,
    acting,
    onFocus,
}: {
    element: ElementInfo;
    onClick: () => void;
    onFill: (value: string) => void;
    acting: boolean;
    onFocus?: () => void;
}) {
    const [fillValue, setFillValue] = useState("");
    const isInput =
        element.role === "input" ||
        element.role === "textbox" ||
        element.role === "combobox";
    return (
        <div className="border border-border rounded p-2 bg-surface">
            <div className="flex items-center gap-2 flex-wrap text-xs">
                <span className="font-mono text-fg-muted w-6 text-right">{element.index}</span>
                <Badge tone="info">{compactRole(element.role)}</Badge>
                <span className="text-fg-muted">{element.tag}</span>
                <span className="flex-1 min-w-0 truncate">
                    {element.name || element.aria_label || element.placeholder || "(unnamed)"}
                </span>
                {element.disabled ? <Badge tone="warning">disabled</Badge> : null}
                {!element.visible ? <Badge tone="neutral">hidden</Badge> : null}
            </div>
            {element.href ? (
                <div className="text-[11px] text-fg-muted font-mono break-all mt-0.5">
                    {element.href}
                </div>
            ) : null}
            <div className="flex items-center gap-2 mt-1">
                {isInput ? (
                    <>
                        <input
                            type="text"
                            value={fillValue}
                            onChange={(e) => setFillValue(e.target.value)}
                            placeholder="value"
                            className="flex-1 text-xs px-2 py-1 rounded border border-border bg-surface text-fg"
                        />
                        <Button
                            size="sm"
                            variant="secondary"
                            disabled={acting || fillValue.length === 0}
                            onClick={() => { onFill(fillValue); setFillValue(""); }}
                        >
                            Fill
                        </Button>
                    </>
                ) : (
                    <Button
                        size="sm"
                        variant="secondary"
                        disabled={acting}
                        onClick={onClick}
                    >
                        <Hammer size={12} /> Click
                    </Button>
                )}
                {onFocus ? (
                    <Button size="sm" variant="ghost" onClick={onFocus} title="Focus">
                        <Eye size={12} />
                    </Button>
                ) : null}
            </div>
        </div>
    );
}

export function PagePreview({
    observation, isLoading, onObserve, isObserving,
    onClickElement, onFillElement, isActing, onFocusElement,
}: Props) {
    const [showText, setShowText] = useState(false);

    if (isLoading) {
        return (
            <Card>
                <p className="text-sm text-fg-muted">Loading observation…</p>
            </Card>
        );
    }

    if (!observation) {
        return (
            <Card className="space-y-2">
                <div className="flex items-center gap-2">
                    <AlertCircle size={16} className="text-warning" />
                    <p className="text-sm text-fg-muted">
                        No observation yet. Click Observe to capture the current page.
                    </p>
                </div>
                <Button
                    size="sm"
                    variant="primary"
                    onClick={onObserve}
                    loading={isObserving}
                >
                    Observe
                </Button>
            </Card>
        );
    }

    return (
        <Card className="space-y-3">
            <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                    <div className="text-sm font-medium truncate">
                        {observation.title || "(untitled)"}
                    </div>
                    <div className="text-xs text-fg-muted font-mono break-all">
                        {observation.url}
                    </div>
                    <div className="flex items-center gap-2 mt-1 text-xs">
                        <Badge tone="info">{observation.observation_id}</Badge>
                        <span className="text-fg-muted">
                            {observation.elements.length} elements
                        </span>
                        {observation.truncated_elements ? (
                            <Badge tone="warning">elements truncated</Badge>
                        ) : null}
                        {observation.truncated_text ? (
                            <Badge tone="warning">text truncated</Badge>
                        ) : null}
                    </div>
                </div>
                <Button
                    size="sm"
                    variant="secondary"
                    onClick={onObserve}
                    loading={isObserving}
                    title="Re-observe"
                >
                    <Eye size={12} /> Observe
                </Button>
            </div>

            <div>
                <button
                    onClick={() => setShowText(!showText)}
                    className="flex items-center gap-1 text-xs text-fg-muted hover:text-fg"
                >
                    {showText ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                    Visible text
                </button>
                {showText ? (
                    <pre className="mt-1 text-xs whitespace-pre-wrap break-words max-h-64 overflow-auto bg-surface border border-border rounded p-2">
                        {observation.visible_text || "(no visible text)"}
                    </pre>
                ) : null}
            </div>

            <div className="space-y-1">
                <div className="text-xs font-medium">Interactive elements</div>
                {observation.elements.length === 0 ? (
                    <p className="text-xs text-fg-muted">
                        No interactive elements found on this page.
                    </p>
                ) : (
                    <div className="space-y-1 max-h-[600px] overflow-auto">
                        {observation.elements.map((element) => (
                            <ElementRow
                                key={element.index}
                                element={element}
                                onClick={() => onClickElement(element.index)}
                                onFill={(value) => onFillElement(element.index, value)}
                                acting={isActing}
                                onFocus={
                                    onFocusElement ? () => onFocusElement(element) : undefined
                                }
                            />
                        ))}
                    </div>
                )}
            </div>
        </Card>
    );
}