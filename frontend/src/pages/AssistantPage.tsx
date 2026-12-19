import { useEffect, useMemo, useState } from "react";
import { Info, Square, X } from "lucide-react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  useApproval, useDecideApproval, useCancelTask, useConversations, useCreateConversation,
  useCreateTask, useDeleteConversation, useMessages, useModelPreferences,
  useModels, useProviderStatus, useTask, useTaskSteps, useTasks,
} from "../api/queries";
import { apiClient } from "../api/client";
import { AgentModeToggle, type AssistantMode } from "../components/agent/AgentModeToggle";
import { VisualTargetPreview, getVisualProposal } from "../components/agent/VisualTargetPreview";
import { GroundedResults } from "../components/agent/GroundedResults";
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
  onFileAction,
}: {
  task: Task;
  onNewTask: () => void;
  onFileAction: (instruction: string) => void;
}) {
  const taskQuery = useTask(task.public_id);
  const currentTask = taskQuery.data ?? task;
  const { events, error, isTerminal } = useTaskEventStream(task.public_id);
  const cancel = useCancelTask();
  const approvalEvent = [...events].reverse().find(e => e.kind === "approval.requested");
  const approvalId = currentTask.status === "waiting_for_approval" && approvalEvent
    ? Number(approvalEvent.payload.approval_id) : null;
  const approvalQuery = useApproval(approvalId);
  const decideApproval = useDecideApproval();
  const openCompanion = useMutation({mutationFn: apiClient.openDesktopCompanion, onSuccess: r => notify.success(r.message), onError: e => notify.error(e.message)});
  const approval = approvalQuery.data;
  const stepsQuery = useTaskSteps(task.public_id);
  const { refetch } = stepsQuery;
  useEffect(() => { void refetch(); }, [events.length, currentTask.status, refetch]);
  const files = new Map<string, string>();
  for (const step of stepsQuery.data?.items ?? []) {
    if (step.tool_name !== "filesystem.search_files" || step.status !== "succeeded") continue;
    const results = step.output_json?.results;
    if (!Array.isArray(results)) continue;
    for (const result of results) {
      if (result && typeof result.path === "string" && typeof result.filename === "string") files.set(result.path, result.filename);
    }
  }

  const isTerminalStatus = isTerminal || TERMINAL.includes(currentTask.status);
  const lastPhase = [...events].reverse().find(event => event.kind === "execution.phase");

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

      {lastPhase && <Card className="space-y-1">
        <div className="text-xs text-fg-muted">{isTerminalStatus ? "Last execution stage" : "Current execution stage"}</div>
        <p className="text-sm font-medium">{String(lastPhase.payload.message ?? lastPhase.payload.stage ?? "")}</p>
        <div className="text-xs text-fg-muted font-mono">{String(lastPhase.payload.stage ?? "")}</div>
      </Card>}
      {!isTerminalStatus && lastPhase?.payload.stage === "desktop_focus_required" && (
        <Card className="border-warning/40 space-y-2">
          <h3 className="text-sm font-semibold">Waiting for foreground access</h3>
          <p className="text-sm">Select the requested window on the Windows taskbar. Keep that window active; the current task will continue automatically. If Windows refuses focus, the optional companion can assist.</p>
          <Button size="sm" loading={openCompanion.isPending} onClick={() => openCompanion.mutate()}>Open optional companion</Button>
          <p className="text-xs text-fg-muted">No terminal or script is required. You can also cancel this task; do not submit a duplicate task.</p>
        </Card>
      )}
      {currentTask.error && <Card className="border-danger/40"><p className="text-sm text-danger">{currentTask.error}</p></Card>}
      {error ? (
        <Card className="border-danger/40">
          <p className="text-sm text-danger">
            Event stream error: {error.code} — {error.message}
          </p>
        </Card>
      ) : null}

      {approval && approval.status === "pending" && <Card className="border-warning/40 space-y-2">
        <h3 className="text-sm font-semibold">Action requires your approval</h3>
        <p className="text-sm">{String(approval.payload.description ?? approval.payload.tool_name ?? approval.scope)}</p>
        {getVisualProposal(approval.payload.arguments) && <VisualTargetPreview proposal={getVisualProposal(approval.payload.arguments)!}/>}
        <details open={!getVisualProposal(approval.payload.arguments)}><summary className="text-xs cursor-pointer text-fg-muted">Exact approved arguments</summary><pre className="text-xs whitespace-pre-wrap break-all">{JSON.stringify(approval.payload.arguments, null, 2)}</pre></details>
        <p className="text-xs text-fg-muted">Check the target application and action before approving. Only these arguments will be authorized.</p>
        {approval.expires_at && <p className="text-xs text-fg-muted">Approval expires at {new Date(approval.expires_at).toLocaleTimeString()}.</p>}
        <div className="flex gap-2">
          {(["granted", "denied"] as const).map(decision => <Button key={decision} size="sm" variant={decision === "granted" ? "primary" : "secondary"}
            loading={decideApproval.isPending} onClick={async () => {
              try { await decideApproval.mutateAsync({approvalId: approval.id, decision}); }
              catch (err) { notify.error(err instanceof Error ? err.message : "Approval request failed."); }
            }}>{decision === "granted" ? "Approve action" : "Deny"}</Button>)}
        </div>
      </Card>}
      {files.size > 0 && <Card className="space-y-3">
        <h3 className="text-sm font-semibold">Matching files ({files.size})</h3>
        {Array.from(files.entries()).map(([path, name]) => <div key={path} className="border border-border rounded p-3 space-y-2">
          <div className="font-medium text-sm">{name}</div>
          <div className="text-xs font-mono break-all select-all">{path}</div>
          <div className="flex gap-2 flex-wrap">
            <Button size="sm" variant="secondary" disabled={!isTerminalStatus} onClick={() => onFileAction(`reveal file "${path}"`)}>Show in Explorer</Button>
            <Button size="sm" variant="secondary" disabled={!isTerminalStatus} onClick={() => onFileAction(`open file "${path}"`)}>Open file</Button>
          </div>
        </div>)}
      </Card>}
      {(stepsQuery.data?.items ?? []).filter(step => step.status === "succeeded" && (step.tool_name?.startsWith("browser.") || step.tool_name?.startsWith("integrations.") || step.tool_name === "search.federated")).map((step, index) =>
        <GroundedResults key={`grounded-${index}`} tool={step.tool_name ?? ""} data={step.output_json ?? {}} disabled={!isTerminalStatus} onAction={onFileAction}/>
      )}
      {(stepsQuery.data?.items ?? []).filter(step => step.status === "succeeded" && ["desktop.list_running_apps", "desktop.list_installed_apps", "desktop.list_windows", "desktop.get_active_window", "desktop.launch_named_app", "desktop.switch_named_window", "desktop.open_named_window", "desktop.read_window_text", "desktop.prepare_action", "desktop.execute_prepared_action", "desktop.inspect_controls"].includes(step.tool_name ?? "")).map((step, index) => {
        const data = step.output_json ?? {};
        const proposal = data.proposal && typeof data.proposal === "object" ? data.proposal as Record<string, unknown> : null;
        const items = Array.isArray(data.items) ? data.items : data.window ? [data.window] : [];
        return <Card key={`desktop-${index}`} className="space-y-2">
          <h3 className="text-sm font-semibold">Desktop results</h3>
          {items.map((item, i) => <div key={i} className="border border-border rounded p-2 text-sm break-all">
            {String(item.display_name ?? item.title ?? item.name ?? item.process_name ?? "Unnamed window")}
            {item.pid != null && <div className="text-xs text-fg-muted">PID: {String(item.pid)}</div>}
          </div>)}
          {typeof data.message === "string" && <p className="text-sm">{data.message}</p>}
          {data.source === "ocr" && <div className="flex flex-wrap gap-2 items-center">
            <Badge tone="info">Local OCR</Badge>
            <Badge tone="neutral">{data.region_kind === "content" ? "Document / editor" : "Whole window"}</Badge>
            {typeof data.occluded_fraction === "number" && data.occluded_fraction > 0 && <Badge tone="warning">{(data.occluded_fraction * 100).toFixed(1)}% masked</Badge>}
            {data.low_confidence === true && <Badge tone="warning">Review recognition</Badge>}
            {typeof data.average_confidence === "number" && <span className="text-xs text-fg-muted">Mean region confidence: {data.average_confidence}% (engine estimate)</span>}
          </div>}
          {data.source === "accessibility" && <Badge tone="neutral">UI Automation</Badge>}
          {typeof data.text === "string" && <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words text-sm select-text border border-border rounded p-2">{data.text}</pre>}
          {data.truncated === true && <p className="text-xs text-fg-muted">Partial result. Some content may be missing.</p>}
          {data.source === "ocr" && Array.isArray(data.regions) && <details className="border border-border rounded p-2">
            <summary className="cursor-pointer text-sm font-medium">Recognized text regions ({data.regions.length})</summary>
            <p className="text-xs text-fg-muted mt-2">Snapshot: {String(data.image_width)} × {String(data.image_height)} px · {String(data.language ?? "")}. Boxes are image-relative, not actionable controls. OCR is approximate.</p>
            <div className="space-y-1 mt-2 max-h-72 overflow-auto">
              {data.regions.map((region, i) => <div key={i} className="border-b border-border py-1.5">
                <div className="text-sm break-words">{String(region.text ?? "")}</div>
                <div className="text-xs text-fg-muted font-mono">[{Array.isArray(region.bounds) ? region.bounds.join(", ") : "unknown"}] · confidence {String(region.confidence)}%</div>
              </div>)}
            </div>
          </details>}
          {proposal && proposal.method === "visual_click" && <VisualTargetPreview proposal={proposal}/>}
          {proposal && proposal.method !== "visual_click" && <div className="border border-border rounded p-3 text-sm space-y-1">
            <Badge tone="warning">Preview only · approval required</Badge>
            <div>Window: {String(proposal.window_title)}</div>
            <div>Control: {String(proposal.control_name)} · {String(proposal.control_role)}</div>
            <div>Action: {String(proposal.method)}</div>
          </div>}
          {Array.isArray(data.controls) && <div className="max-h-80 overflow-auto space-y-1">
            {data.controls.map((control, i) => <div key={i} className="border border-border rounded p-2 text-sm">
              <div className="font-medium select-all">{String(control.label)}</div>
              <div className="text-xs text-fg-muted">{String(control.role)} · {Array.isArray(control.actions) ? control.actions.join(", ") : ""}</div>
              {control.automation_id && <div className="text-xs text-fg-muted font-mono select-all">{String(control.automation_id)}</div>}
            </div>)}
            {data.controls.length === 0 && <p className="text-sm">No accessible actionable controls found.</p>}
          </div>}
          {data.method === "visual_click" && data.issued === true && <div className="text-sm space-y-1">
            <Badge tone={data.screen_change === "changed" ? "info" : "neutral"}>{data.screen_change === "changed" ? "Screen change observed" : data.screen_change === "unchanged" ? "No significant change" : "After-state unavailable"}</Badge>
            {data.verification_method === "ocr_counter_increment" && <p className="text-sm">Observed counter: {String(data.before_value)} → {String(data.after_value)}</p>}
            {typeof data.change_fraction === "number" && <p className="text-xs text-fg-muted">Changed pixels: {(data.change_fraction*100).toFixed(2)}% · does not establish objective completion.</p>}
          </div>}
          {step.tool_name === "desktop.execute_prepared_action" && <Badge tone={data.verified === true ? "success" : "warning"}>{data.verified === true ? "State verified" : "Outcome requires review"}</Badge>}
          {typeof data.target === "string" && step.tool_name === "desktop.launch_named_app" && <p className="text-sm">Launch requested: {data.target}</p>}
          {!items.length && !data.target && !data.message && <p className="text-sm">No entries returned.</p>}
        </Card>;
      })}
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
  const taskHistory = useTasks();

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

  const activeTaskQuery = useTask(activeTask?.public_id ?? null);
  const taskRunning = activeTask !== null && !TERMINAL.includes((activeTaskQuery.data ?? activeTask).status);

  const composerDisabled =
    createTask.isPending ||
    (mode === "chat" && (taskRunning || !effectiveModel || !reachable));

  const disabledReason =
    mode === "chat" && taskRunning
      ? "An agent task is running. Finish or cancel it before chatting."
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
              if (taskRunning) {
                notify.warning("Finish or cancel the active task first.");
                return;
              }
              setMode(m);
            }}
            disabled={streaming.isStreaming || taskRunning}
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

        {mode === "agent" && <div className="border-b border-border p-2 flex gap-2 items-center">
          <label htmlFor="agent-history" className="text-xs">Task history</label>
          <select id="agent-history" className="min-w-0 flex-1 bg-transparent text-sm" disabled={taskRunning} value={activeTask?.public_id ?? ""} onChange={e => setActiveTask(taskHistory.data?.items.find(t => t.public_id === e.target.value) ?? null)}>
            <option value="">Select previous task</option>
            {(taskHistory.data?.items ?? []).map(t => <option key={t.public_id} value={t.public_id}>{t.instruction} — {activeTaskQuery.data?.public_id === t.public_id ? activeTaskQuery.data.status : t.status}</option>)}
          </select>
        </div>}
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
            key={activeTask.public_id}
            task={activeTask}
            onNewTask={() => setActiveTask(null)}
            onFileAction={handleAgentSend}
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