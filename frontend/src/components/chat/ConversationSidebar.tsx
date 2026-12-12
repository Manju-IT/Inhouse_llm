import { MessageSquare, Plus, Trash2 } from "lucide-react";
import type { Conversation } from "../../api/types";
import { Button } from "../primitives/Button";

interface Props {
  conversations: Conversation[];
  currentId: number | null;
  onSelect: (id: number) => void;
  onNew: () => void;
  onDelete: (id: number) => void;
  isDeleting?: boolean;
}

export function ConversationSidebar({
  conversations,
  currentId,
  onSelect,
  onNew,
  onDelete,
  isDeleting = false,
}: Props) {
  return (
    <aside className="w-64 border-r border-border bg-surface-muted flex flex-col shrink-0">
      <div className="p-3 border-b border-border">
        <Button
          variant="primary"
          size="sm"
          onClick={onNew}
          className="w-full justify-center"
        >
          <Plus size={14} /> New conversation
        </Button>
      </div>
      <div className="flex-1 overflow-auto p-2">
        {conversations.length === 0 ? (
          <p className="text-xs text-fg-muted px-2 py-4">
            No conversations yet. Start one above.
          </p>
        ) : (
          conversations.map((c) => {
            const isActive = c.id === currentId;
            const title = c.title?.trim() || `Conversation ${c.id}`;
            return (
              <div
                key={c.id}
                className={`group flex items-center gap-1 rounded mb-0.5 ${
                  isActive
                    ? "bg-accent/10 text-accent"
                    : "text-fg-muted hover:bg-surface hover:text-fg"
                }`}
              >
                <button
                  type="button"
                  onClick={() => onSelect(c.id)}
                  className="flex items-center gap-2 px-2 py-1.5 text-sm flex-1 min-w-0 text-left"
                  title={title}
                >
                  <MessageSquare size={14} className="shrink-0" />
                  <span className="truncate">{title}</span>
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(c.id)}
                  disabled={isDeleting}
                  className="opacity-0 group-hover:opacity-100 px-1 py-1 text-fg-muted hover:text-danger disabled:opacity-30"
                  aria-label={`Delete ${title}`}
                  title="Delete conversation"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}