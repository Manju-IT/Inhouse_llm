import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "./client";
import type {
  ApprovalStatus,
  BrowserSessionCreate,
  ChatRequest,
  ClickRequest,
  FillRequest,
  IndexStartRequest,
  IntegrationProviderName,
  IntegrationSearchRequest,
  ModelPreferences,
  NavigateRequest,
  PressKeyRequest,
  ProviderConfig,
  ScrollRequest,
  SearchRequest,
  SearchRootCreate,
  SearchRootUpdate,
  SelectRequest,
  TaskStatus,
  UserSettings,
} from "./types";

const TERMINAL_TASK: TaskStatus[] = [
  "completed", "partially_completed", "failed", "cancelled", "interrupted",
];

// --- status / info -----------------------------------------------------

export function useHealth() {
  return useQuery({
    queryKey: ["health"], queryFn: () => apiClient.health(), refetchInterval: 10_000,
  });
}
export function useInfo() {
  return useQuery({ queryKey: ["info"], queryFn: () => apiClient.info() });
}
export function useCapabilities() {
  return useQuery({
    queryKey: ["capabilities"], queryFn: () => apiClient.capabilities(),
    refetchInterval: 15_000,
  });
}

// --- settings ----------------------------------------------------------

export function useUserSettings() {
  return useQuery({ queryKey: ["settings"], queryFn: () => apiClient.getSettings() });
}
export function useUpdateSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (partial: Partial<UserSettings>) => apiClient.updateSettings(partial),
    onSuccess: (data) => qc.setQueryData(["settings"], data),
  });
}
export function useResetSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.resetSettings(),
    onSuccess: (data) => qc.setQueryData(["settings"], data),
  });
}

// --- tasks -------------------------------------------------------------

export function useTasks(limit = 50) {
  return useQuery({
    queryKey: ["tasks", limit], queryFn: () => apiClient.listTasks(limit),
    refetchInterval: 5_000,
  });
}
export function useTask(publicId: string | null) {
  return useQuery({
    queryKey: ["task", publicId],
    queryFn: () => apiClient.getTask(publicId!),
    enabled: publicId !== null,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return 3_000;
      return TERMINAL_TASK.includes(data.status) ? false : 3_000;
    },
  });
}
export function useTaskPlans(publicId: string | null) {
  return useQuery({
    queryKey: ["taskPlans", publicId],
    queryFn: () => apiClient.listTaskPlans(publicId!),
    enabled: publicId !== null,
  });
}
export function useTaskSteps(publicId: string | null) {
  return useQuery({
    queryKey: ["taskSteps", publicId],
    queryFn: () => apiClient.listTaskSteps(publicId!),
    enabled: publicId !== null,
  });
}
export function useCreateTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (instruction: string) => apiClient.createTask(instruction),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["tasks"] });
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
  });
}
export function useCancelTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ publicId, reason }: { publicId: string; reason?: string }) =>
      apiClient.cancelTask(publicId, reason),
    onSuccess: (updated, vars) => {
      qc.invalidateQueries({ queryKey: ["tasks"] });
      qc.setQueryData(["task", vars.publicId], updated);
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
  });
}

// --- approvals ---------------------------------------------------------

export function useApprovals(status?: ApprovalStatus, limit = 100) {
  return useQuery({
    queryKey: ["approvals", status ?? "all", limit],
    queryFn: () => apiClient.listApprovals(status, limit),
    refetchInterval: 5_000,
  });
}
export function useApproval(approvalId: number | null) {
  return useQuery({
    queryKey: ["approval", approvalId],
    queryFn: () => apiClient.getApproval(approvalId!),
    enabled: approvalId !== null,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return 3_000;
      return data.status === "pending" ? 3_000 : false;
    },
  });
}
export function useDecideApproval() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (args: {
      approvalId: number; decision: "granted" | "denied"; note?: string;
    }) => apiClient.decideApproval(args.approvalId, args.decision, args.note),
    onSuccess: (data) => {
      qc.setQueryData(["approval", data.id], data);
      qc.invalidateQueries({ queryKey: ["approvals"] });
      qc.invalidateQueries({ queryKey: ["tasks"] });
      qc.invalidateQueries({ queryKey: ["task"] });
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
  });
}

// --- audit -------------------------------------------------------------

export function useAuditEvents(limit = 200) {
  return useQuery({
    queryKey: ["audit", limit], queryFn: () => apiClient.listAuditEvents(limit),
  });
}

// --- models / inference -----------------------------------------------

export function useModels(refresh = false) {
  return useQuery({
    queryKey: ["models", refresh],
    queryFn: () => apiClient.listModels(refresh),
    staleTime: 60_000,
  });
}
export function useRefreshModels() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.refreshModels(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["models"] });
      qc.invalidateQueries({ queryKey: ["capabilities"] });
    },
  });
}
export function useProviderStatus() {
  return useQuery({
    queryKey: ["providerStatus"], queryFn: () => apiClient.providerStatus(),
    refetchInterval: 15_000,
  });
}
export function useModelPreferences() {
  return useQuery({
    queryKey: ["modelPreferences"], queryFn: () => apiClient.getModelPreferences(),
  });
}
export function useUpdateModelPreferences() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (changes: Partial<ModelPreferences>) => apiClient.updateModelPreferences(changes),
    onSuccess: (data) => {
      qc.setQueryData(["modelPreferences"], data);
      qc.invalidateQueries({ queryKey: ["capabilities"] });
    },
  });
}
export function useSetActiveModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (chat_model: string | null) => apiClient.setActiveModel(chat_model),
    onSuccess: (data) => {
      qc.setQueryData(["modelPreferences"], data);
      qc.invalidateQueries({ queryKey: ["capabilities"] });
    },
  });
}
export function useProviderConfig() {
  return useQuery({ queryKey: ["providerConfig"], queryFn: () => apiClient.getProviderConfig() });
}
export function useUpdateProviderConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (changes: Partial<ProviderConfig>) => apiClient.updateProviderConfig(changes),
    onSuccess: (data) => qc.setQueryData(["providerConfig"], data),
  });
}
export function useRuntimeInfo() {
  return useQuery({
    queryKey: ["runtimeInfo"], queryFn: () => apiClient.runtimeInfo(),
    refetchInterval: 3_000,
  });
}
export function useConversations(limit = 50) {
  return useQuery({
    queryKey: ["conversations", limit],
    queryFn: () => apiClient.listConversations(limit),
  });
}
export function useCreateConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { title?: string | null; model_name?: string | null }) =>
      apiClient.createConversation(input),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
}
export function useDeleteConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiClient.deleteConversation(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["conversations"] });
      qc.invalidateQueries({ queryKey: ["messages"] });
    },
  });
}
export function useMessages(conversationId: number | null) {
  return useQuery({
    queryKey: ["messages", conversationId],
    queryFn: () => conversationId === null
      ? Promise.resolve({ items: [], total: 0 })
      : apiClient.listMessages(conversationId),
    enabled: conversationId !== null,
  });
}
export function useChat() {
  return useMutation({
    mutationFn: (payload: ChatRequest) => apiClient.chat(payload),
  });
}
export function useAgentTools() {
  return useQuery({
    queryKey: ["agentTools"], queryFn: () => apiClient.listAgentTools(),
    staleTime: 30_000,
  });
}
export function useAgentStatus() {
  return useQuery({
    queryKey: ["agentStatus"], queryFn: () => apiClient.getAgentStatus(),
    refetchInterval: 5_000,
  });
}

// --- search ------------------------------------------------------------

export function useSearch() {
  return useMutation({
    mutationFn: (payload: SearchRequest) => apiClient.search(payload),
  });
}
export function useSearchProviders() {
  return useQuery({
    queryKey: ["searchProviders"],
    queryFn: () => apiClient.searchProviders(),
    staleTime: 60_000,
  });
}

// --- filesystem --------------------------------------------------------

export function useDrives() {
  return useQuery({
    queryKey: ["drives"], queryFn: () => apiClient.listDrives(),
    staleTime: 60_000,
  });
}
export function useUserFolders() {
  return useQuery({
    queryKey: ["userFolders"], queryFn: () => apiClient.listUserFolders(),
    staleTime: 60_000,
  });
}
export function useSearchRoots() {
  return useQuery({
    queryKey: ["searchRoots"], queryFn: () => apiClient.listSearchRoots(),
    refetchInterval: 30_000,
  });
}
export function useCreateSearchRoot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: SearchRootCreate) => apiClient.createSearchRoot(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["searchRoots"] });
      qc.invalidateQueries({ queryKey: ["knowledgeSummary"] });
    },
  });
}
export function useUpdateSearchRoot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (args: { rootId: number; changes: SearchRootUpdate }) =>
      apiClient.updateSearchRoot(args.rootId, args.changes),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["searchRoots"] }),
  });
}
export function useDeleteSearchRoot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (rootId: number) => apiClient.deleteSearchRoot(rootId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["searchRoots"] });
      qc.invalidateQueries({ queryKey: ["knowledgeSummary"] });
    },
  });
}
export function useBrowseDirectory() {
  return useMutation({
    mutationFn: (args: { path: string; includeHidden?: boolean }) =>
      apiClient.browseDirectory(args.path, args.includeHidden ?? false),
  });
}

// --- documents ---------------------------------------------------------

export function useReadDocument() {
  return useMutation({
    mutationFn: (args: { path: string; maxChars?: number }) =>
      apiClient.readDocument(args.path, args.maxChars),
  });
}
export function useCompareDocuments() {
  return useMutation({
    mutationFn: (args: { pathA: string; pathB: string; maxChars?: number }) =>
      apiClient.compareDocuments(args.pathA, args.pathB, args.maxChars),
  });
}

// --- knowledge --------------------------------------------------------

export function useKnowledgeSummary() {
  return useQuery({
    queryKey: ["knowledgeSummary"],
    queryFn: () => apiClient.knowledgeSummary(),
    refetchInterval: 15_000,
  });
}
export function useKnowledgeStatus() {
  return useQuery({
    queryKey: ["knowledgeStatus"],
    queryFn: () => apiClient.knowledgeStatus(),
    refetchInterval: 2_000,
  });
}
export function useIndexRuns(limit = 20) {
  return useQuery({
    queryKey: ["indexRuns", limit],
    queryFn: () => apiClient.listIndexRuns(limit),
    refetchInterval: 10_000,
  });
}
export function useSupportedFormats() {
  return useQuery({
    queryKey: ["supportedFormats"],
    queryFn: () => apiClient.supportedFormats(),
    staleTime: 300_000,
  });
}
export function useStartIndexing() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: IndexStartRequest) => apiClient.startIndexing(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["knowledgeStatus"] });
      qc.invalidateQueries({ queryKey: ["indexRuns"] });
    },
  });
}
export function useCancelIndexing() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.cancelIndexing(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["knowledgeStatus"] });
      qc.invalidateQueries({ queryKey: ["indexRuns"] });
    },
  });
}

// --- browser ----------------------------------------------------------

export function useBrowserAvailability() {
  return useQuery({
    queryKey: ["browserAvailability"],
    queryFn: () => apiClient.browserAvailability(),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

export function useBrowserSessions(limit = 20) {
  return useQuery({
    queryKey: ["browserSessions", limit],
    queryFn: () => apiClient.listBrowserSessions(limit),
    refetchInterval: 10_000,
  });
}

export function useLaunchBrowser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: BrowserSessionCreate) => apiClient.launchBrowser(payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["browserSessions"] });
      qc.invalidateQueries({ queryKey: ["browserTabs"] });
      qc.invalidateQueries({ queryKey: ["browserAvailability"] });
    },
  });
}

export function useCloseBrowser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiClient.closeBrowser(),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["browserSessions"] });
      qc.invalidateQueries({ queryKey: ["browserTabs"] });
      qc.invalidateQueries({ queryKey: ["browserDownloads"] });
      qc.invalidateQueries({ queryKey: ["browserAvailability"] });
    },
  });
}

export function useBrowserTabs() {
  return useQuery({
    queryKey: ["browserTabs"],
    queryFn: () => apiClient.listBrowserTabs(),
    refetchInterval: 5_000,
    retry: 1,
  });
}

export function useOpenBrowserTab() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (url: string | null) => apiClient.openBrowserTab(url),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useCloseBrowserTab() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tabId: string) => apiClient.closeBrowserTab(tabId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useSwitchBrowserTab() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tabId: string) => apiClient.switchBrowserTab(tabId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserNavigate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: NavigateRequest) => apiClient.browserNavigate(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserBack() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tabId: string) => apiClient.browserBack(tabId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserForward() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tabId: string) => apiClient.browserForward(tabId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserRefresh() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (tabId: string) => apiClient.browserRefresh(tabId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserObserve() {
  return useMutation({
    mutationFn: (tabId: string) => apiClient.browserObserve(tabId),
  });
}

export function useBrowserClick() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: ClickRequest) => apiClient.browserClick(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserFill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: FillRequest) => apiClient.browserFill(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserSelect() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: SelectRequest) => apiClient.browserSelect(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserPressKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: PressKeyRequest) => apiClient.browserPressKey(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserScroll() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: ScrollRequest) => apiClient.browserScroll(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserTabs"] }),
  });
}

export function useBrowserScreenshot() {
  return useMutation({
    mutationFn: (args: { tabId: string; fullPage?: boolean }) =>
      apiClient.browserScreenshot(args.tabId, args.fullPage ?? false),
  });
}

export function useBrowserDownloads(tabId?: string) {
  return useQuery({
    queryKey: ["browserDownloads", tabId ?? "all"],
    queryFn: () => apiClient.listBrowserDownloads(tabId),
    refetchInterval: 5_000,
    retry: 1,
  });
}

export function useOpenBrowserDownload() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (downloadId: string) => apiClient.openBrowserDownload(downloadId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["browserDownloads"] }),
  });
}

// --- integrations ----------------------------------------------------

export function useIntegrationProviders() {
  return useQuery({
    queryKey: ["integrationProviders"],
    queryFn: () => apiClient.listIntegrationProviders(),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

export function useIntegrationAccounts() {
  return useQuery({
    queryKey: ["integrationAccounts"],
    queryFn: () => apiClient.listIntegrationAccounts(),
    refetchInterval: 15_000,
  });
}

export function useCredentialsBackend() {
  return useQuery({
    queryKey: ["credentialsBackend"],
    queryFn: () => apiClient.credentialsBackend(),
    refetchOnWindowFocus: false,
    staleTime: 60_000,
  });
}

export function useIntegrationOAuthStart() {
  return useMutation({
    mutationFn: (provider: IntegrationProviderName) =>
      apiClient.integrationOAuthStart(provider),
  });
}

export function useDisconnectIntegrationAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (accountId: number) => apiClient.disconnectIntegrationAccount(accountId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["integrationAccounts"] });
      qc.invalidateQueries({ queryKey: ["integrationProviders"] });
    },
  });
}

export function useRefreshIntegrationAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (accountId: number) => apiClient.refreshIntegrationAccount(accountId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["integrationAccounts"] }),
  });
}

export function useIntegrationSearch() {
  return useMutation({
    mutationFn: (payload: IntegrationSearchRequest) => apiClient.searchIntegration(payload),
  });
}

export function useIntegrationFetchItem() {
  return useMutation({
    mutationFn: (args: {
      provider: IntegrationProviderName;
      itemId: string;
      accountId?: number | null;
      maxBodyChars?: number;
    }) =>
      apiClient.fetchIntegrationItem(
        args.provider, args.itemId, args.accountId, args.maxBodyChars,
      ),
  });
}

export function useIntegrationAttachments() {
  return useMutation({
    mutationFn: (args: {
      provider: IntegrationProviderName;
      itemId: string;
      accountId?: number | null;
    }) =>
      apiClient.listIntegrationAttachments(args.provider, args.itemId, args.accountId),
  });
}

export function useDownloadIntegrationAttachment() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (args: {
      provider: IntegrationProviderName;
      accountId: number;
      itemId: string;
      attachmentId: string;
    }) =>
      apiClient.downloadIntegrationAttachment(
        args.provider, args.accountId, args.itemId, args.attachmentId,
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["knowledgeSummary"] });
    },
  });
}

export function useIntegrationOpenUrl() {
  return useMutation({
    mutationFn: (args: {
      provider: IntegrationProviderName;
      itemId: string;
      accountId?: number | null;
    }) =>
      apiClient.integrationOpenUrl(args.provider, args.itemId, args.accountId),
  });
}