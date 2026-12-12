import { Bot, User } from "lucide-react";
import type { MessageRole } from "../../api/types";

interface Props {
  role: MessageRole;
  content: string;
  streaming?: boolean;
  modelName?: string | null;
  error?: string | null;
  timestamp?: string | null;
}

export function ChatMessage({
  role,
  content,
  streaming = false,
  modelName = null,
  error = null,
  timestamp = null,
}: Props) {
  const isAssistant = role === "assistant";
  const Icon = isAssistant ? Bot : User;
  return (
    <div
      className={`flex gap-3 ${isAssistant ? "" : "flex-row-reverse"}`}
    >
      <div
        className={`w-8 h-8 rounded-full flex items-center justify-center shrink-0 ${
          isAssistant
            ? "bg-accent/15 text-accent"
            : "bg-surface-muted text-fg-muted"
        }`}
        aria-hidden="true"
      >
        <Icon size={16} />
      </div>
      <div
        className={`min-w-0 max-w-[75%] ${
          isAssistant ? "items-start" : "items-end text-right"
        } flex flex-col`}
      >
        <div
          className={`px-3 py-2 rounded-lg whitespace-pre-wrap break-words text-sm ${
            isAssistant
              ? "bg-surface-muted text-fg"
              : "bg-accent text-accent-fg"
          }`}
        >
          {content || (streaming ? "" : " ")}
          {streaming && content.length === 0 ? (
            <span className="inline-block w-2 h-4 align-middle bg-current opacity-60 animate-pulse" />
          ) : null}
        </div>
        {error ? (
          <div className="mt-1 text-xs text-danger">{error}</div>
        ) : null}
        <div className="mt-1 flex items-center gap-2 text-[11px] text-fg-muted">
          {isAssistant && modelName ? (
            <span className="font-mono">{modelName}</span>
          ) : null}
          {timestamp ? (
            <span>{new Date(timestamp).toLocaleTimeString()}</span>
          ) : null}
        </div>
      </div>
    </div>
  );
}