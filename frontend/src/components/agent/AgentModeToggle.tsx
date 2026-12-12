import { Bot, MessageSquare } from "lucide-react";

export type AssistantMode = "chat" | "agent";

interface Props {
  mode: AssistantMode;
  onChange: (mode: AssistantMode) => void;
  disabled?: boolean;
}

export function AgentModeToggle({ mode, onChange, disabled = false }: Props) {
  return (
    <div
      className="inline-flex border border-border rounded-md overflow-hidden text-xs"
      role="tablist"
    >
      <button
        role="tab"
        aria-selected={mode === "chat"}
        onClick={() => onChange("chat")}
        disabled={disabled}
        className={`flex items-center gap-1 px-3 py-1.5 ${
          mode === "chat"
            ? "bg-accent text-accent-fg"
            : "bg-surface text-fg-muted hover:bg-surface-muted"
        } disabled:opacity-50 disabled:cursor-not-allowed`}
      >
        <MessageSquare size={12} /> Chat
      </button>
      <button
        role="tab"
        aria-selected={mode === "agent"}
        onClick={() => onChange("agent")}
        disabled={disabled}
        className={`flex items-center gap-1 px-3 py-1.5 border-l border-border ${
          mode === "agent"
            ? "bg-accent text-accent-fg"
            : "bg-surface text-fg-muted hover:bg-surface-muted"
        } disabled:opacity-50 disabled:cursor-not-allowed`}
      >
        <Bot size={12} /> Agent
      </button>
    </div>
  );
}