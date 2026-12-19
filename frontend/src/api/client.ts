import type {
  ActionResult,
  AccountList,
  AgentStatus,
  Approval,
  ApprovalList,
  ApprovalStatus,
  AuditEventList,
  BrowserAvailability,
  BrowserSession,
  BrowserSessionCreate,
  BrowserSessionList,
  BrowserTabList,
  CancelResponse,
  CapabilitiesResponse,
  ChatRequest,
  ChatResponse,
  ClickRequest,
  CompareResult,
  Conversation,
  ConversationList,
  CredentialBackendStatus,
  DirectoryListing,
  DocumentRead,
  DownloadList,
  DesktopHelperResult,
  DesktopOcrDiagnostic,
  DownloadResult,
  DriveInfo,
  ExecutionStepDetailList,
  FillRequest,
  HealthResponse,
  IndexCancelResponse,
  IndexRun,
  IndexRunList,
  IndexStartRequest,
  IndexSummary,
  InfoResponse,
  IntegrationAccount,
  IntegrationAttachmentList,
  IntegrationProviderList,
  IntegrationProviderName,
  IntegrationHit,
  IntegrationSearchRequest,
  IntegrationSearchResults,
  KnowledgeStatus,
  Message,
  MessageList,
  ModelListResponse,
  ModelMetadata,
  ModelPreferences,
  NavigateRequest,
  ObserveResponse,
  PlanList,
  PressKeyRequest,
  ProviderConfig,
  ProviderStatus,
  RuntimeInfo,
  ScreenshotResponse,
  ScrollRequest,
  SearchProviderStatusList,
  SearchRequest,
  SearchResults,
  SearchRoot,
  SearchRootCreate,
  SearchRootList,
  SearchRootUpdate,
  SelectRequest,
  SessionResponse,
  StreamEvent,
  SupportedFormats,
  TabInfo,
  Task,
  TaskEvent,
  TaskEventList,
  TaskList,
  ToolListResponse,
  ToolSummary,
  UserFolder,
  UserSettings,
  OAuthStartResponse,
} from "./types";

const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8765"
).replace(/\/$/, "");

let cachedToken: string | null = null;

export class ApiError extends Error {
  code: string;
  status: number;
  details: Record<string, unknown>;
  constructor(
    code: string, message: string, status: number,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

async function ensureToken(forceRefresh = false): Promise<string> {
  if (!cachedToken || forceRefresh) {
    cachedToken = (await fetchSessionToken()).token;
  }
  return cachedToken;
}

async function fetchJson<T>(
  path: string, options: RequestInit = {}, requireToken = false,
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (requireToken) {
    headers.set("X-PersonalOS-Token", await ensureToken());
  }
  let response: Response;
  try {
    const signal = options.signal ?? AbortSignal.timeout(25000);
    response = await fetch(`${API_BASE_URL}${path}`, { ...options, headers, signal });
  } catch (err) {
    const timedOut = err instanceof DOMException && err.name === "TimeoutError";
    const message = timedOut ? "Backend request timed out. Check task history before resubmitting a write."
      : `Request to ${API_BASE_URL} failed (connection, browser policy, or backend unavailable).`;
    throw new ApiError(timedOut ? "request_timeout" : "network_error", message, 0);
  }
  if (!response.ok) {
    let code = `http_${response.status}`;
    let message = response.statusText || `Request failed (${response.status})`;
    let details: Record<string, unknown> = {};
    try {
      const body = await response.json() as {
        error?: { code?: string; message?: string; details?: Record<string, unknown> };
      };
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
        details = body.error.details ?? {};
      }
    } catch { /* keep defaults */ }
    if (response.status === 403) cachedToken = null;
    throw new ApiError(code, message, response.status, details);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

async function fetchSessionToken(): Promise<SessionResponse> {
  return fetchJson<SessionResponse>("/api/v1/session");
}

async function* parseSseFrames(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<string, void, void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        yield frame;
        boundary = buffer.indexOf("\n\n");
      }
    }
    if (buffer.trim()) yield buffer;
  } finally {
    reader.releaseLock();
  }
}

function parseSseFrame(frame: string): { event: string; data: string } | null {
  let event = "message";
  const dataLines: string[] = [];
  for (const rawLine of frame.split("\n")) {
    const line = rawLine.replace(/\r$/, "");
    if (!line) continue;
    if (line.startsWith(":")) continue;
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
  }
  if (dataLines.length === 0) return null;
  return { event, data: dataLines.join("\n") };
}

export interface StreamChatHandlers {
  onEvent: (event: StreamEvent) => void;
  signal?: AbortSignal;
}

export interface StreamTaskEventHandlers {
  onEvent: (event: TaskEvent) => void;
  signal?: AbortSignal;
}

export const apiClient = {
  baseUrl: API_BASE_URL,

  // --- core / status ---------------------------------------------------
  health(): Promise<HealthResponse> { return fetchJson("/api/v1/health"); },
  info(): Promise<InfoResponse> { return fetchJson("/api/v1/info"); },
  capabilities(): Promise<CapabilitiesResponse> { return fetchJson("/api/v1/capabilities"); },
  session(): Promise<SessionResponse> { return fetchSessionToken(); },
  openDesktopProbe(): Promise<DesktopHelperResult> {
    return fetchJson("/api/v1/desktop/diagnostics/probe", { method: "POST" }, true);
  },
  openDesktopCompanion(): Promise<DesktopHelperResult> {
    return fetchJson("/api/v1/desktop/diagnostics/companion", { method: "POST" }, true);
  },
  runDesktopOcrDiagnostic(): Promise<DesktopOcrDiagnostic> {
    return fetchJson("/api/v1/desktop/diagnostics/ocr", { method: "POST" }, true);
  },

  // --- settings --------------------------------------------------------
  getSettings(): Promise<UserSettings> { return fetchJson("/api/v1/settings"); },
  updateSettings(partial: Partial<UserSettings>): Promise<UserSettings> {
    return fetchJson("/api/v1/settings", { method: "PUT", body: JSON.stringify(partial) }, true);
  },
  resetSettings(): Promise<UserSettings> {
    return fetchJson("/api/v1/settings", { method: "DELETE" }, true);
  },

  // --- tasks -----------------------------------------------------------
  listTasks(limit = 50): Promise<TaskList> {
    return fetchJson(`/api/v1/tasks?limit=${limit}`);
  },
  getTask(publicId: string): Promise<Task> {
    return fetchJson(`/api/v1/tasks/${encodeURIComponent(publicId)}`);
  },
  createTask(instruction: string, maxIterations?: number): Promise<Task> {
    const body: Record<string, unknown> = { instruction };
    if (maxIterations !== undefined) body.max_iterations = maxIterations;
    return fetchJson("/api/v1/tasks", { method: "POST", body: JSON.stringify(body) }, true);
  },
  cancelTask(publicId: string, reason?: string): Promise<Task> {
    return fetchJson(
      `/api/v1/tasks/${encodeURIComponent(publicId)}/cancel`,
      { method: "POST", body: JSON.stringify({ reason: reason ?? null }) },
      true,
    );
  },
  listTaskPlans(publicId: string): Promise<PlanList> {
    return fetchJson(`/api/v1/tasks/${encodeURIComponent(publicId)}/plans`);
  },
  listTaskSteps(publicId: string): Promise<ExecutionStepDetailList> {
    return fetchJson(`/api/v1/tasks/${encodeURIComponent(publicId)}/steps`);
  },
  listTaskEvents(publicId: string, since = 0, limit = 500): Promise<TaskEventList> {
    return fetchJson(
      `/api/v1/tasks/${encodeURIComponent(publicId)}/events?since=${since}&limit=${limit}`,
    );
  },
  async streamTaskEvents(
    publicId: string, since: number, handlers: StreamTaskEventHandlers,
  ): Promise<void> {
    const url = `${API_BASE_URL}/api/v1/tasks/${encodeURIComponent(publicId)}/events/stream?since=${since}`;
    let response: Response;
    try {
      response = await fetch(url, {
        method: "GET",
        headers: { Accept: "text/event-stream" },
        signal: handlers.signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      throw new ApiError(
        "network_error",
        err instanceof Error ? `Cannot reach backend: ${err.message}` : "Cannot reach backend.",
        0,
      );
    }
    if (!response.ok) {
      throw new ApiError(
        `http_${response.status}`,
        `Task event stream failed (${response.status}).`,
        response.status,
      );
    }
    if (!response.body) throw new ApiError("no_stream", "Empty stream body.", 0);
    for await (const rawFrame of parseSseFrames(response.body)) {
      const parsed = parseSseFrame(rawFrame);
      if (!parsed) continue;
      try {
        const event = JSON.parse(parsed.data) as TaskEvent;
        handlers.onEvent(event);
      } catch { /* skip malformed */ }
    }
  },

  // --- approvals -------------------------------------------------------
  listApprovals(status?: ApprovalStatus, limit = 100): Promise<ApprovalList> {
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    params.set("limit", String(limit));
    return fetchJson(`/api/v1/approvals?${params.toString()}`);
  },
  getApproval(approvalId: number): Promise<Approval> {
    return fetchJson(`/api/v1/approvals/${approvalId}`);
  },
  decideApproval(
    approvalId: number, decision: "granted" | "denied", note?: string,
  ): Promise<Approval> {
    return fetchJson(
      `/api/v1/approvals/${approvalId}/decision`,
      { method: "POST", body: JSON.stringify({ decision, note: note ?? null }) },
      true,
    );
  },

  // --- audit -----------------------------------------------------------
  listAuditEvents(limit = 200): Promise<AuditEventList> {
    return fetchJson(`/api/v1/audit?limit=${limit}`);
  },

  // --- conversations ---------------------------------------------------
  listConversations(limit = 50): Promise<ConversationList> {
    return fetchJson(`/api/v1/conversations?limit=${limit}`);
  },
  createConversation(input: { title?: string | null; model_name?: string | null }): Promise<Conversation> {
    return fetchJson("/api/v1/conversations", { method: "POST", body: JSON.stringify(input) }, true);
  },
  deleteConversation(id: number): Promise<void> {
    return fetchJson(`/api/v1/conversations/${id}`, { method: "DELETE" }, true);
  },
  listMessages(id: number, limit = 500): Promise<MessageList> {
    return fetchJson(`/api/v1/conversations/${id}/messages?limit=${limit}`);
  },
  appendMessage(
    id: number,
    input: {
      role: Message["role"]; content: string;
      tool_name?: string | null; tool_call_id?: string | null;
      task_id?: number | null; extra?: Record<string, unknown> | null;
    },
  ): Promise<Message> {
    return fetchJson(
      `/api/v1/conversations/${id}/messages`,
      { method: "POST", body: JSON.stringify(input) },
      true,
    );
  },

  // --- models ----------------------------------------------------------
  listModels(refresh = false): Promise<ModelListResponse> {
    return fetchJson(`/api/v1/models?refresh=${refresh ? "true" : "false"}`);
  },
  refreshModels(): Promise<ModelListResponse> {
    return fetchJson("/api/v1/models/refresh", { method: "POST" }, true);
  },
  providerStatus(): Promise<ProviderStatus> { return fetchJson("/api/v1/models/status"); },
  runtimeInfo(): Promise<RuntimeInfo> { return fetchJson("/api/v1/models/runtime"); },
  getModel(name: string): Promise<ModelMetadata> {
    return fetchJson(`/api/v1/models/${encodeURIComponent(name)}`);
  },
  getModelPreferences(): Promise<ModelPreferences> {
    return fetchJson("/api/v1/models/preferences");
  },
  updateModelPreferences(changes: Partial<ModelPreferences>): Promise<ModelPreferences> {
    return fetchJson(
      "/api/v1/models/preferences",
      { method: "PUT", body: JSON.stringify(changes) },
      true,
    );
  },
  setActiveModel(chat_model: string | null): Promise<ModelPreferences> {
    return fetchJson("/api/v1/models/active", { method: "PUT", body: JSON.stringify({ chat_model }) }, true);
  },
  getProviderConfig(): Promise<ProviderConfig> { return fetchJson("/api/v1/provider/config"); },
  updateProviderConfig(changes: Partial<ProviderConfig>): Promise<ProviderConfig> {
    return fetchJson("/api/v1/provider/config", { method: "PUT", body: JSON.stringify(changes) }, true);
  },

  // --- inference -------------------------------------------------------
  chat(payload: ChatRequest): Promise<ChatResponse> {
    return fetchJson("/api/v1/inference/chat", { method: "POST", body: JSON.stringify(payload) }, true);
  },
  async streamChat(payload: ChatRequest, handlers: StreamChatHandlers): Promise<void> {
    const headers = new Headers();
    headers.set("Accept", "text/event-stream");
    headers.set("Content-Type", "application/json");
    headers.set("X-PersonalOS-Token", await ensureToken());
    let response: Response;
    try {
      response = await fetch(`${API_BASE_URL}/api/v1/inference/stream`, {
        method: "POST", headers, body: JSON.stringify(payload), signal: handlers.signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      throw new ApiError(
        "network_error",
        err instanceof Error ? `Cannot reach backend: ${err.message}` : "Cannot reach backend.",
        0,
      );
    }
    if (!response.ok) {
      let code = `http_${response.status}`;
      let message = `Stream failed (${response.status})`;
      let details: Record<string, unknown> = {};
      try {
        const body = await response.json();
        if (body?.error) {
          code = body.error.code ?? code;
          message = body.error.message ?? message;
          details = body.error.details ?? {};
        }
      } catch { /* keep defaults */ }
      if (response.status === 403) cachedToken = null;
      throw new ApiError(code, message, response.status, details);
    }
    if (!response.body) throw new ApiError("no_stream", "Empty stream body.", 0);
    for await (const rawFrame of parseSseFrames(response.body)) {
      const parsed = parseSseFrame(rawFrame);
      if (!parsed) continue;
      let event: StreamEvent;
      try {
        event = JSON.parse(parsed.data) as StreamEvent;
      } catch {
        handlers.onEvent({
          kind: "error", text_delta: null, tool_call: null,
          finish_reason: null, usage: null,
          error_code: "malformed_sse",
          error_message: "Received a malformed stream frame.", model: null,
        });
        continue;
      }
      handlers.onEvent(event);
      if (event.kind === "done" || event.kind === "error") return;
    }
  },
  cancelInference(requestId: string): Promise<CancelResponse> {
    return fetchJson(
      "/api/v1/inference/cancel",
      { method: "POST", body: JSON.stringify({ request_id: requestId }) },
      true,
    );
  },

  // --- agent -----------------------------------------------------------
  listAgentTools(): Promise<ToolListResponse> {
    return fetchJson("/api/v1/agent/tools");
  },
  getAgentTool(toolId: string): Promise<ToolSummary> {
    return fetchJson(`/api/v1/agent/tools/${encodeURIComponent(toolId)}`);
  },
  getAgentStatus(): Promise<AgentStatus> {
    return fetchJson("/api/v1/agent/status");
  },

  // --- search ----------------------------------------------------------
  search(payload: SearchRequest): Promise<SearchResults> {
    return fetchJson("/api/v1/search", { method: "POST", body: JSON.stringify(payload) });
  },
  searchProviders(): Promise<SearchProviderStatusList> {
    return fetchJson("/api/v1/search/providers");
  },

  // --- filesystem ------------------------------------------------------
  listDrives(): Promise<DriveInfo[]> { return fetchJson("/api/v1/filesystem/drives"); },
  listUserFolders(): Promise<UserFolder[]> { return fetchJson("/api/v1/filesystem/user-folders"); },
  listSearchRoots(): Promise<SearchRootList> {
    return fetchJson("/api/v1/filesystem/search-roots");
  },
  createSearchRoot(payload: SearchRootCreate): Promise<SearchRoot> {
    return fetchJson(
      "/api/v1/filesystem/search-roots",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  updateSearchRoot(rootId: number, changes: SearchRootUpdate): Promise<SearchRoot> {
    return fetchJson(
      `/api/v1/filesystem/search-roots/${rootId}`,
      { method: "PATCH", body: JSON.stringify(changes) },
      true,
    );
  },
  deleteSearchRoot(rootId: number): Promise<void> {
    return fetchJson(
      `/api/v1/filesystem/search-roots/${rootId}`,
      { method: "DELETE" },
      true,
    );
  },
  browseDirectory(path: string, includeHidden = false, limit = 200): Promise<DirectoryListing> {
    return fetchJson(
      "/api/v1/filesystem/browse",
      {
        method: "POST",
        body: JSON.stringify({ path, include_hidden: includeHidden, limit }),
      },
    );
  },

  // --- documents -------------------------------------------------------
  readDocument(path: string, maxChars?: number): Promise<DocumentRead> {
    return fetchJson(
      "/api/v1/documents/read",
      { method: "POST", body: JSON.stringify({ path, max_chars: maxChars ?? null }) },
    );
  },
  compareDocuments(pathA: string, pathB: string, maxChars?: number): Promise<CompareResult> {
    return fetchJson(
      "/api/v1/documents/compare",
      {
        method: "POST",
        body: JSON.stringify({ path_a: pathA, path_b: pathB, max_chars: maxChars ?? null }),
      },
    );
  },

  // --- knowledge -------------------------------------------------------
  knowledgeSummary(): Promise<IndexSummary> {
    return fetchJson("/api/v1/knowledge/summary");
  },
  knowledgeStatus(): Promise<KnowledgeStatus> {
    return fetchJson("/api/v1/knowledge/status");
  },
  listIndexRuns(limit = 20): Promise<IndexRunList> {
    return fetchJson(`/api/v1/knowledge/runs?limit=${limit}`);
  },
  supportedFormats(): Promise<SupportedFormats> {
    return fetchJson("/api/v1/knowledge/formats");
  },
  startIndexing(payload: IndexStartRequest = {}): Promise<IndexRun> {
    return fetchJson(
      "/api/v1/knowledge/index",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  cancelIndexing(): Promise<IndexCancelResponse> {
    return fetchJson("/api/v1/knowledge/index/cancel", { method: "POST" }, true);
  },

  // --- browser ---------------------------------------------------------
  browserAvailability(): Promise<BrowserAvailability> {
    return fetchJson("/api/v1/browser/availability");
  },
  listBrowserSessions(limit = 20): Promise<BrowserSessionList> {
    return fetchJson(`/api/v1/browser/sessions?limit=${limit}`);
  },
  launchBrowser(payload: BrowserSessionCreate): Promise<BrowserSession> {
    return fetchJson(
      "/api/v1/browser/sessions",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  closeBrowser(): Promise<void> {
    return fetchJson("/api/v1/browser/sessions/current", { method: "DELETE" }, true);
  },
  listBrowserTabs(): Promise<BrowserTabList> {
    return fetchJson("/api/v1/browser/tabs");
  },
  openBrowserTab(url: string | null): Promise<TabInfo> {
    return fetchJson(
      "/api/v1/browser/tabs",
      { method: "POST", body: JSON.stringify({ url }) },
      true,
    );
  },
  closeBrowserTab(tabId: string): Promise<void> {
    return fetchJson(
      `/api/v1/browser/tabs/${encodeURIComponent(tabId)}`,
      { method: "DELETE" },
      true,
    );
  },
  switchBrowserTab(tabId: string): Promise<TabInfo> {
    return fetchJson(
      "/api/v1/browser/tabs/active",
      { method: "POST", body: JSON.stringify({ tab_id: tabId }) },
      true,
    );
  },
  browserNavigate(payload: NavigateRequest): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/navigate",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  browserBack(tabId: string): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/back",
      { method: "POST", body: JSON.stringify({ tab_id: tabId }) },
      true,
    );
  },
  browserForward(tabId: string): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/forward",
      { method: "POST", body: JSON.stringify({ tab_id: tabId }) },
      true,
    );
  },
  browserRefresh(tabId: string): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/refresh",
      { method: "POST", body: JSON.stringify({ tab_id: tabId }) },
      true,
    );
  },
  browserObserve(tabId: string): Promise<ObserveResponse> {
    return fetchJson(
      "/api/v1/browser/observe",
      { method: "POST", body: JSON.stringify({ tab_id: tabId }) },
    );
  },
  browserClick(payload: ClickRequest): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/click",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  browserFill(payload: FillRequest): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/fill",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  browserSelect(payload: SelectRequest): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/select",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  browserPressKey(payload: PressKeyRequest): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/press",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  browserScroll(payload: ScrollRequest): Promise<ActionResult> {
    return fetchJson(
      "/api/v1/browser/scroll",
      { method: "POST", body: JSON.stringify(payload) },
      true,
    );
  },
  browserScreenshot(tabId: string, fullPage = false): Promise<ScreenshotResponse> {
    return fetchJson(
      "/api/v1/browser/screenshot",
      { method: "POST", body: JSON.stringify({ tab_id: tabId, full_page: fullPage }) },
    );
  },
  listBrowserDownloads(tabId?: string): Promise<DownloadList> {
    const suffix = tabId ? `?tab_id=${encodeURIComponent(tabId)}` : "";
    return fetchJson(`/api/v1/browser/downloads${suffix}`);
  },
  openBrowserDownload(downloadId: string): Promise<Record<string, unknown>> {
    return fetchJson(
      `/api/v1/browser/downloads/${encodeURIComponent(downloadId)}/open`,
      { method: "POST" },
      true,
    );
  },

  // --- integrations ----------------------------------------------------
  listIntegrationProviders(): Promise<IntegrationProviderList> {
    return fetchJson("/api/v1/integrations/providers");
  },
  listIntegrationAccounts(): Promise<AccountList> {
    return fetchJson("/api/v1/integrations/accounts");
  },
  credentialsBackend(): Promise<CredentialBackendStatus> {
    return fetchJson("/api/v1/integrations/credentials-backend");
  },
  integrationOAuthStart(provider: IntegrationProviderName): Promise<OAuthStartResponse> {
    return fetchJson(
      `/api/v1/integrations/oauth/start/${encodeURIComponent(provider)}`,
      { method: "POST" },
      true,
    );
  },
  disconnectIntegrationAccount(accountId: number): Promise<void> {
    return fetchJson(
      `/api/v1/integrations/accounts/${accountId}`,
      { method: "DELETE" },
      true,
    );
  },
  refreshIntegrationAccount(accountId: number): Promise<IntegrationAccount> {
    return fetchJson(
      `/api/v1/integrations/accounts/${accountId}/refresh`,
      { method: "POST" },
      true,
    );
  },
  searchIntegration(payload: IntegrationSearchRequest): Promise<IntegrationSearchResults> {
    return fetchJson(
      "/api/v1/integrations/search",
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  fetchIntegrationItem(
    provider: IntegrationProviderName,
    itemId: string,
    accountId?: number | null,
    maxBodyChars?: number,
  ): Promise<IntegrationHit> {
    return fetchJson(
      "/api/v1/integrations/fetch",
      {
        method: "POST",
        body: JSON.stringify({
          provider,
          item_id: itemId,
          account_id: accountId ?? null,
          max_body_chars: maxBodyChars ?? 20000,
        }),
      },
    );
  },
  listIntegrationAttachments(
    provider: IntegrationProviderName,
    itemId: string,
    accountId?: number | null,
  ): Promise<IntegrationAttachmentList> {
    return fetchJson(
      "/api/v1/integrations/attachments/list",
      {
        method: "POST",
        body: JSON.stringify({ provider, item_id: itemId, account_id: accountId ?? null }),
      },
    );
  },
  downloadIntegrationAttachment(
    provider: IntegrationProviderName,
    accountId: number,
    itemId: string,
    attachmentId: string,
  ): Promise<DownloadResult> {
    return fetchJson(
      "/api/v1/integrations/attachments/download",
      {
        method: "POST",
        body: JSON.stringify({
          provider, account_id: accountId, item_id: itemId, attachment_id: attachmentId,
        }),
      },
      true,
    );
  },
  integrationOpenUrl(
    provider: IntegrationProviderName,
    itemId: string,
    accountId?: number | null,
  ): Promise<{ provider: IntegrationProviderName; item_id: string; url: string }> {
    return fetchJson(
      "/api/v1/integrations/open-url",
      {
        method: "POST",
        body: JSON.stringify({ provider, item_id: itemId, account_id: accountId ?? null }),
      },
    );
  },
};