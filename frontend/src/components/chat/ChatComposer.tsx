import { useState } from "react";
import { Send, Square } from "lucide-react";
import { Button } from "../primitives/Button";

interface Props {
  disabled?: boolean;
  disabledReason?: string;
  isStreaming?: boolean;
  onSend: (text: string) => void;
  onCancel: () => void;
  placeholder?: string;
}

export function ChatComposer({
  disabled = false,
  disabledReason,
  isStreaming = false,
  onSend,
  onCancel,
  placeholder = "Describe what you want to do, or ask a question…",
}: Props) {
  const [value, setValue] = useState("");

  const submit = () => {
    const trimmed = value.trim();
    if (!trimmed || disabled || isStreaming) return;
    onSend(trimmed);
    setValue("");
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="border-t border-border bg-surface p-3">
      {disabled && disabledReason ? (
        <p className="text-xs text-warning mb-2">{disabledReason}</p>
      ) : null}
      <div className="flex items-end gap-2">
        <textarea
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={placeholder}
          disabled={disabled || isStreaming}
          rows={2}
          className="flex-1 resize-none px-3 py-2 rounded-md border border-border bg-surface text-fg placeholder:text-fg-muted/60 focus:outline-none focus:ring-2 focus:ring-accent/40 disabled:opacity-60"
          maxLength={20000}
        />
        {isStreaming ? (
          <Button variant="danger" onClick={onCancel} title="Stop">
            <Square size={14} /> Stop
          </Button>
        ) : (
          <Button
            variant="primary"
            onClick={submit}
            disabled={disabled || value.trim().length === 0}
          >
            <Send size={14} /> Send
          </Button>
        )}
      </div>
      <p className="text-[11px] text-fg-muted mt-1">
        Enter to send · Shift+Enter for a new line
      </p>
    </div>
  );
}