import { useEffect, useRef } from "react";
import { ChatMessage } from "./ChatMessage";
import type { MessageRole } from "../../api/types";

export interface ChatItem {
  id: string;
  role: MessageRole;
  content: string;
  streaming?: boolean;
  modelName?: string | null;
  error?: string | null;
  timestamp?: string | null;
}

interface Props {
  items: ChatItem[];
  emptyHint?: string;
}

export function ChatMessageList({ items, emptyHint }: Props) {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [items]);

  if (items.length === 0) {
    return (
      <div className="flex-1 flex items-center justify-center text-sm text-fg-muted p-8">
        {emptyHint ?? "Start the conversation by sending a message."}
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-auto p-6 space-y-4">
      {items.map((item) => (
        <ChatMessage
          key={item.id}
          role={item.role}
          content={item.content}
          streaming={item.streaming}
          modelName={item.modelName}
          error={item.error}
          timestamp={item.timestamp}
        />
      ))}
      <div ref={bottomRef} />
    </div>
  );
}