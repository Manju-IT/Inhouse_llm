import { useEffect, useMemo, useState } from "react";
import { Info, Square, X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import {
  useCancelTask, useConversations, useCreateConversation,
  useCreateTask, useDeleteConversation, useMessages, useModelPreferences,
  useModels, useProviderStatus, useTask,
} from "../api/queries";
import { apiClient } from "../api/client";
import { AgentModeToggle, type AssistantMode } from "../components/agent/AgentModeToggle";
import { ExecutionTimeline } from "../components/agent/ExecutionTimeline";
import { ChatComposer } from "../components/chat/ChatComposer";
import { ChatMessageList, type ChatItem } from "../components/chat/ChatMessageList";
import { ConversationSidebar } from "../components/chat/ConversationSidebar";
import { ModelPicker } from "../components/chat/ModelPicker";
import { Badge, type BadgeTone } from "../components/primitives/Badge";
import { Button } from "../components/primitives/Button";
import { Card } from "../components/primitives/Card";
import { Spinner } from "../components/primitives/Spinner";
import { useStreamingChat } from "../hooks/useStreamingChat";
import { useTaskEventStream } from "../hooks/useTaskEventStream";
import { notify } from "../lib/notify";
import type { Task, TaskStatus } from "../api/types";

const TERMINAL: TaskStatus[] = [
  "completed", "partially_completed", "failed", "cancelled", "interrupted",
];

function taskTone(status: TaskStatus): BadgeTone {
  switch (status) {
    case "completed": return "success";
    case "failed":
    case "interrupted": return "danger";
    case "cancelled": return "neutral";
    case "waiting_for_approval": return "warning";
    case "running":
    case "queued": return "info";
    default: return "neutral";
  }
}

// ---------------------------------------------------------------------
// Agent task panel (inline sub-component)
// ---------------------------------------------------------------------

function AgentTaskPanel({
  task,
  onNewTask,
}: {
  task: Task;
  onNewTask: () => void;
}) {
  const taskQuery = useTask(task.public_id);
  const currentTask = taskQuery.data ?? task;
  const { events, error, isTerminal } = useTaskEventStream(task.public_id);
  const cancel = useCancelTask();

  const isTerminalStatus = isTerminal || TERMINAL.includes(currentTask.status);

  const handleCancel = async () => {
    try {
      await cancel.mutateAsync({ publicId: currentTask.public_id });
      notify.info("Cancellation requested.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to cancel task.");
    }
  };

  return (
    <div className="flex-1 overflow-auto p-4 space-y-3">
      <Card className="space-y-2">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="text-xs text-fg-muted">Objective</div>
            <p className="text-sm font-medium break-words">
              {currentTask.instruction}
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Badge tone={taskTone(currentTask.status)}>{currentTask.status}</Badge>
            {!isTerminalStatus ? (
              <Button
                size="sm" variant="ghost"
                onClick={handleCancel}
                loading={cancel.isPending}
              >
                <Square size={12} /> Cancel
              </Button>
            ) : (
              <Button size="sm" variant="secondary" onClick={onNewTask}>
                <X size={12} /> New task
              </Button>
            )}
          </div>
        </div>
        <div className="text-[11px] text-fg-muted font-mono">
          {currentTask.public_id}
        </div>
      </Card>

      {error ? (
        <Card className="border-danger/40">
          <p className="text-sm text-danger">
            Event stream error: {error.code} — {error.message}
          </p>
        </Card>
      ) : null}

      <ExecutionTimeline
        events={events}
        emptyHint={
          currentTask.status === "queued"
            ? "Queued. The agent will begin shortly…"
            : "Starting agent…"
        }
      />
    </div>
  );
}

// ---------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------

export default function AssistantPage() {
  const qc = useQueryClient();
  const modelsQuery = useModels();
  const prefsQuery = useModelPreferences();
  const statusQuery = useProviderStatus();
  const conversationsQuery = useConversations();

  const [mode, setMode] = useState<AssistantMode>("chat");
  const [currentConversationId, setCurrentConversationId] = useState<number | null>(null);
  const [draftModel, setDraftModel] = useState<string | null>(null);
  const [optimisticItems, setOptimisticItems] = useState<ChatItem[]>([]);
  const [activeTask, setActiveTask] = useState<Task | null>(null);

  const messagesQuery = useMessages(currentConversationId);
  const createConversation = useCreateConversation();
  const deleteConversation = useDeleteConversation();
  const createTask = useCreateTask();
  const streaming = useStreamingChat();

  const models = modelsQuery.data?.models ?? [];
  const serverPrefs = prefsQuery.data;
  const reachable = statusQuery.data?.reachable === true;

  const effectiveModel = useMemo(() => {
    if (draftModel && models.some((m) => m.name === draftModel)) return draftModel;
    if (serverPrefs?.chat_model && models.some((m) => m.name === serverPrefs.chat_model)) {
      return serverPrefs.chat_model;
    }
    const textModel = models.find((m) => m.capabilities.text_generation === true);
    return textModel?.name ?? models[0]?.name ?? null;
  }, [draftModel, serverPrefs, models]);

  // Reset optimistic chat when conversation changes (unless streaming).
  useEffect(() => {
    if (!currentConversationId) {
      if (!streaming.isStreaming) setOptimisticItems([]);
      return;
    }
    if (streaming.isStreaming) return;
    if (messagesQuery.data) setOptimisticItems([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentConversationId, messagesQuery.data?.total, streaming.isStreaming]);

  const displayChatItems: ChatItem[] = useMemo(() => {
    const serverItems: ChatItem[] = (messagesQuery.data?.items ?? []).map((m) => ({
      id: `srv-${m.id}`,
      role: m.role,
      content: m.content,
      timestamp: m.created_at,
    }));
    return [...serverItems, ...optimisticItems];
  }, [messagesQuery.data, optimisticItems]);

  const startNewConversation = () => {
    if (streaming.isStreaming) {
      notify.warning("Finish or stop the current stream first.");
      return;
    }
    setCurrentConversationId(null);
    setOptimisticItems([]);
  };
  const handleSelectConversation = (id: number) => {
    if (streaming.isStreaming) {
      notify.warning("Finish or stop the current stream first.");
      return;
    }
    setCurrentConversationId(id);
  };
  const handleDeleteConversation = async (id: number) => {
    if (!window.confirm("Delete this conversation?")) return;
    try {
      await deleteConversation.mutateAsync(id);
      if (currentConversationId === id) {
        setCurrentConversationId(null);
        setOptimisticItems([]);
      }
      notify.success("Conversation deleted.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to delete conversation.");
    }
  };

  const handleModelSelect = async (name: string) => {
    setDraftModel(name);
    try {
      await apiClient.setActiveModel(name);
      qc.invalidateQueries({ queryKey: ["modelPreferences"] });
      qc.invalidateQueries({ queryKey: ["capabilities"] });
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to persist model choice.");
    }
  };

  // -------------------------------------------------------------------
  // Chat send (unchanged from Phase 2)
  // -------------------------------------------------------------------
  const handleChatSend = async (text: string) => {
    if (!effectiveModel) {
      notify.error("No model available. Install a model in Ollama first.");
      return;
    }
    if (!reachable) {
      notify.error("Ollama is unreachable. Start it and try again.");
      return;
    }
    let conversationId = currentConversationId;
    try {
      if (!conversationId) {
        const created = await createConversation.mutateAsync({
          title: text.slice(0, 80),
          model_name: effectiveModel,
        });
        conversationId = created.id;
        setCurrentConversationId(created.id);
      }
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to create conversation.");
      return;
    }

    const userItem: ChatItem = {
      id: `opt-user-${Date.now()}`,
      role: "user",
      content: text,
      timestamp: new Date().toISOString(),
    };
    const assistantId = `opt-asst-${Date.now()}`;
    const assistantItem: ChatItem = {
      id: assistantId, role: "assistant", content: "",
      streaming: true, modelName: effectiveModel,
    };
    setOptimisticItems((prev) => [...prev, userItem, assistantItem]);

    await streaming.start(
      {
        model: effectiveModel,
        conversation_id: conversationId,
        messages: [{ role: "user", content: text }],
      },
      {
        onDelta: (delta) => {
          setOptimisticItems((prev) =>
            prev.map((item) => item.id === assistantId
              ? { ...item, content: item.content + delta } : item),
          );
        },
        onDone: () => {
          setOptimisticItems((prev) =>
            prev.map((item) => item.id === assistantId
              ? { ...item, streaming: false } : item),
          );
          qc.invalidateQueries({ queryKey: ["messages", conversationId] });
          qc.invalidateQueries({ queryKey: ["conversations"] });
          setTimeout(() => {
            setOptimisticItems((prev) => prev.filter(
              (item) => item.id !== userItem.id && item.id !== assistantId,
            ));
          }, 250);
        },
        onError: (code, message) => {
          setOptimisticItems((prev) =>
            prev.map((item) => item.id === assistantId
              ? {
                  ...item, streaming: false,
                  error: code === "cancelled" ? "Cancelled." : `${code}: ${message}`,
                }
              : item),
          );
          if (code !== "cancelled") notify.error(`${code}: ${message}`);
        },
      },
    );
  };

  // -------------------------------------------------------------------
  // Agent send
  // -------------------------------------------------------------------
  const handleAgentSend = async (text: string) => {
    try {
      const task = await createTask.mutateAsync(text);
      setActiveTask(task);
      notify.success("Task created. The agent will begin executing.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to create task.");
    }
  };

  const handleSend = async (text: string) => {
    if (mode === "chat") await handleChatSend(text);
    else await handleAgentSend(text);
  };

  const handleCancel = async () => {
    if (mode === "chat") await streaming.cancel();
  };

  const composerDisabled =
    activeTask !== null ||
    (mode === "chat" && (!effectiveModel || !reachable));

  const disabledReason =
    activeTask !== null
      ? "An agent task is running. Cancel or finish it to start another."
      : mode === "chat" && !reachable
        ? "Ollama is unreachable. Start the Ollama service and try again."
        : mode === "chat" && !effectiveModel
          ? "No model installed. Add one from the Models page."
          : undefined;

  return (
    <div className="h-full flex -m-6">
      <ConversationSidebar
        conversations={conversationsQuery.data?.items ?? []}
        currentId={currentConversationId}
        onSelect={handleSelectConversation}
        onNew={startNewConversation}
        onDelete={handleDeleteConversation}
        isDeleting={deleteConversation.isPending}
      />
      <div className="flex-1 flex flex-col min-w-0">
        <div className="border-b border-border p-3 flex items-center gap-3 flex-wrap">
          <div className="text-sm font-semibold shrink-0">Assistant</div>
          <AgentModeToggle
            mode={mode}
            onChange={(m) => {
              if (streaming.isStreaming) {
                notify.warning("Finish or stop the current stream first.");
                return;
              }
              if (activeTask) {
                notify.warning("Finish or cancel the active task first.");
                return;
              }
              setMode(m);
            }}
            disabled={streaming.isStreaming || activeTask !== null}
          />
          {mode === "chat" ? (
            <div className="flex-1 min-w-[220px] max-w-sm">
              <ModelPicker
                models={models}
                selected={effectiveModel}
                onSelect={handleModelSelect}
                disabled={streaming.isStreaming || models.length === 0}
              />
            </div>
          ) : null}
          <div className="text-xs text-fg-muted ml-auto flex items-center gap-1">
            <Info size={12} />
            {mode === "chat"
              ? "Direct model chat. No tool execution."
              : "Agent mode executes registered tools with approvals."}
          </div>
        </div>

        {modelsQuery.isLoading && mode === "chat" ? (
          <div className="p-6"><Spinner label="Loading models…" /></div>
        ) : null}

        {mode === "chat" ? (
          <ChatMessageList
            items={displayChatItems}
            emptyHint="Ask a question to begin."
          />
        ) : activeTask ? (
          <AgentTaskPanel
            task={activeTask}
            onNewTask={() => setActiveTask(null)}
          />
        ) : (
          <div className="flex-1 flex items-center justify-center p-8 text-center">
            <div className="max-w-md space-y-2">
              <p className="text-sm font-medium">Agent mode</p>
              <p className="text-sm text-fg-muted">
                Describe an objective. The agent will plan, propose tool
                calls, request approval when needed, execute, and report
                evidence. Every step is recorded in the audit log and the
                task event stream.
              </p>
            </div>
          </div>
        )}

        <ChatComposer
          disabled={composerDisabled || createTask.isPending}
          disabledReason={disabledReason}
          isStreaming={mode === "chat" && streaming.isStreaming}
          onSend={handleSend}
          onCancel={handleCancel}
          placeholder={
            mode === "chat"
              ? "Ask a question…"
              : "Describe an objective for the agent (e.g. list files in Documents)…"
          }
        />
      </div>
    </div>
  );
}