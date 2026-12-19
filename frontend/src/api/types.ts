// --- Phase 1 types -----------------------------------------------------

export interface HealthResponse {
  task_runner_active?: boolean;
  status: string;
  name: string;
  version: string;
  agent_build?: string;
  desktop_enabled?: boolean;
  desktop_manager_initialized?: boolean;
  desktop_ocr_enabled?: boolean;
  desktop_ocr_auto_fallback?: boolean;
  desktop_ocr_available?: boolean;
  desktop_ocr_reason?: string | null;
  desktop_ocr_language?: string;
  desktop_visual_actions_enabled?: boolean;
  desktop_visual_actions_available?: boolean;
  desktop_visual_actions_reason?: string | null;
  desktop_helpers_available?: boolean;
  desktop_helpers_reason?: string | null;
  desktop_scripts_required?: boolean;
  environment: string;
  started_at: string;
  uptime_seconds: number;
  now: string;
}

export interface InfoResponse {
  name: string;
  version: string;
  environment: string;
  data_dir: string;
  database_path: string;
  storage_dir: string;
  logs_dir: string;
  approved_roots: string[];
  host: string;
  port: number;
  allowed_origins: string[];
}

export interface LlmSnapshot {
  provider: string;
  base_url: string;
  reachable: boolean | null;
  version: string | null;
  default_model: string | null;
  models_cached: number;
  last_checked_at: string | null;
  active_inference: number;
  concurrency_limit: number;
}

export interface CapabilitiesResponse {
  features: {
    browser_automation: boolean;
    desktop_automation: boolean;
    voice: boolean;
    semantic_search: boolean;
  };
  integrations: {
    gmail: boolean;
    outlook: boolean;
    google_drive: boolean;
    calendar: boolean;
  };
  llm: LlmSnapshot;
  database: { engine: string; path: string; initialized: boolean };
  execution_bounds: {
    max_concurrent_tasks: number;
    max_tool_iterations: number;
    max_execution_seconds: number;
    tool_timeout_seconds: number;
  };
}

export interface SessionResponse {
  token: string;
  issued_at: string;
  environment: string;
}

export type ThemeMode = "light" | "dark" | "system";

export interface UserSettings {
  theme: ThemeMode;
  active_model: string | null;
  temperature: number;
  context_length: number;
  selected_search_scopes: string[];
}

export type AuditSeverity = "debug" | "info" | "warning" | "error" | "critical";

export interface AuditEvent {
  id: number;
  task_id: number | null;
  conversation_id: number | null;
  category: string;
  action: string;
  actor: string;
  severity: AuditSeverity;
  message: string;
  details: Record<string, unknown> | null;
  request_id: string | null;
  created_at: string;
}

export interface AuditEventList {
  items: AuditEvent[];
  total: number;
}

export interface Conversation {
  id: number;
  title: string | null;
  model_name: string | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationList {
  items: Conversation[];
  total: number;
}

export type MessageRole = "user" | "assistant" | "system" | "tool";

export interface Message {
  id: number;
  conversation_id: number;
  role: MessageRole;
  content: string;
  tool_name: string | null;
  tool_call_id: string | null;
  task_id: number | null;
  extra: Record<string, unknown> | null;
  created_at: string;
}

export interface MessageList {
  items: Message[];
  total: number;
}

// --- Phase 2 types -----------------------------------------------------

export interface ModelCapabilities {
  text_generation: boolean | null;
  streaming: boolean | null;
  tool_calling: boolean | null;
  structured_output: boolean | null;
  vision: boolean | null;
  embeddings: boolean | null;
  reasoning: boolean | null;
  known_limitations: string[];
}

export interface ModelMetadata {
  provider_id: string;
  name: string;
  family: string | null;
  parameter_size: string | null;
  quantization: string | null;
  size_bytes: number | null;
  modified_at: string | null;
  context_length: number | null;
  capabilities: ModelCapabilities;
}

export type ModelListSource = "live" | "cache" | "empty";

export interface ModelListResponse {
  provider_id: string;
  models: ModelMetadata[];
  discovered_at: string | null;
  source: ModelListSource;
}

export interface ProviderStatus {
  provider_id: string;
  reachable: boolean;
  version: string | null;
  error_code: string | null;
  error_message: string | null;
}

export interface ModelPreferences {
  provider_id: string;
  chat_model: string | null;
  planner_model: string | null;
  embedding_model: string | null;
  vision_model: string | null;
  temperature: number | null;
  context_length: number | null;
  output_limit: number | null;
  request_timeout_seconds: number | null;
  keep_alive: string | null;
  capability_overrides: Record<string, Record<string, unknown>> | null;
}

export interface ProviderConfig {
  provider_id: string;
  enabled: boolean;
  base_url: string | null;
  request_timeout_seconds: number | null;
  concurrency_limit: number;
  keep_alive: string | null;
}

export interface RuntimeInfo {
  active_inference: Record<string, number>;
  concurrency_limit: Record<string, number>;
  pending_cancellations: number;
  last_discovery_at: Record<string, string>;
}

export type ChatRole = "system" | "user" | "assistant" | "tool";
export type ResponseMode = "text" | "json";

export interface ChatMessageInput {
  role: ChatRole;
  content: string;
}

export interface ChatRequest {
  model?: string | null;
  messages: ChatMessageInput[];
  temperature?: number | null;
  context_length?: number | null;
  output_limit?: number | null;
  response_mode?: ResponseMode;
  request_id?: string | null;
  conversation_id?: number | null;
}

export interface ChatUsage {
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  total_duration_ms: number | null;
  load_duration_ms: number | null;
}

export interface ChatResponse {
  model: string;
  message: ChatMessageInput;
  finish_reason: string | null;
  usage: ChatUsage;
}

export type StreamEventKind =
  | "start" | "thinking" | "delta" | "tool_call" | "done" | "error";

export interface StreamEvent {
  kind: StreamEventKind;
  text_delta: string | null;
  tool_call: Record<string, unknown> | null;
  finish_reason: string | null;
  usage: ChatUsage | null;
  error_code: string | null;
  error_message: string | null;
  model: string | null;
}

// --- Phase 3 types -----------------------------------------------------

export type TaskStatus =
  | "created" | "queued" | "running" | "waiting_for_approval"
  | "completed" | "partially_completed" | "failed"
  | "cancelled" | "interrupted";

export interface Task {
  id: number;
  public_id: string;
  conversation_id: number | null;
  instruction: string;
  status: TaskStatus;
  priority: number;
  error: string | null;
  result_summary: string | null;
  max_iterations: number;
  max_seconds: number;
  cancel_requested: boolean;
  cancellation_reason: string | null;
  extra: Record<string, unknown> | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface TaskList {
  items: Task[];
  total: number;
}

export type RiskLevel =
  | "read_only" | "local_reversible" | "local_destructive"
  | "external_write" | "sensitive" | "prohibited";

export type PlanStepKind = "tool_call" | "final" | "ask_user";

export interface PlanStep {
  step_id: string;
  step_index: number;
  kind: PlanStepKind;
  description: string;
  tool_id: string | null;
  tool_input: Record<string, unknown> | null;
  depends_on: string[];
  rationale: string | null;
  expected_outcome: string | null;
  risk_hint: RiskLevel | null;
  timeout_seconds: number | null;
}

export interface Plan {
  id: number;
  task_id: number;
  revision: number;
  rationale: string;
  missing_information: string[];
  created_at: string;
  steps: PlanStep[];
}

export interface PlanList {
  items: Plan[];
  total: number;
}

export type ObservationStatus =
  | "succeeded" | "empty" | "partial" | "unverified"
  | "failed_recoverable" | "failed_permanent"
  | "needs_approval" | "cancelled" | "timeout";

export type VerificationStatus = "verified" | "unverified" | "failed" | "skipped";

export type EvidenceKind = "file" | "url" | "email" | "system" | "tool_output";

export interface Evidence {
  kind: EvidenceKind;
  source: string;
  label: string;
  details: Record<string, unknown>;
}

export interface ExecutionStepDetail {
  id: number;
  task_id: number;
  step_index: number;
  kind: string;
  status: string;
  tool_name: string | null;
  input_json: Record<string, unknown> | null;
  output_json: Record<string, unknown> | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  plan_id: number | null;
  plan_step_id: number | null;
  observation_status: ObservationStatus | null;
  evidence_json: Evidence[] | null;
  verification_status: VerificationStatus | null;
  verification_summary: string | null;
  risk_level: RiskLevel | null;
  scope: string | null;
  duration_ms: number | null;
  attempt_number: number;
  invocation_fingerprint: string | null;
}

export interface ExecutionStepDetailList {
  items: ExecutionStepDetail[];
  total: number;
}

export type TaskEventKind =
  | "execution.phase"
  | "task.started"
  | "plan.created" | "plan.revised"
  | "step.started"
  | "tool.selected" | "tool.executing"
  | "observation.received"
  | "approval.requested" | "approval.decided"
  | "step.completed" | "step.failed"
  | "verification.failed"
  | "replanning"
  | "task.cancelled" | "task.completed" | "task.failed"
  | "task.partially_completed";

export interface TaskEvent {
  seq: number;
  kind: TaskEventKind;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface TaskEventList {
  items: TaskEvent[];
  total: number;
}

export type ApprovalStatus =
  | "pending" | "granted" | "denied" | "expired" | "cancelled";

export interface Approval {
  id: number;
  task_id: number | null;
  step_id: number | null;
  scope: string;
  risk_level: RiskLevel;
  payload: Record<string, unknown>;
  status: ApprovalStatus;
  requested_at: string;
  expires_at?: string | null;
  decided_at: string | null;
  decided_by: string | null;
  note: string | null;
}

export interface ApprovalList {
  items: Approval[];
  total: number;
}

export interface ToolSummary {
  id: string;
  name: string;
  description: string;
  category: string;
  risk: RiskLevel;
  side_effects: string;
  retry_safe: boolean;
  timeout_seconds: number;
  available: boolean;
  unavailable_reason: string | null;
}

export interface ToolListResponse {
  items: ToolSummary[];
  total: number;
}

export interface AgentStatus {
  tools_registered: number;
  task_runner_active: boolean;
  task_runner_poll_seconds: number;
  event_bus_subscribers: number;
}

export type FinalStatus =
  | "completed" | "partially_completed" | "failed"
  | "cancelled" | "needs_user_input";

export interface AgentFinalResult {
  status: FinalStatus;
  summary: string;
  plan_revision: number | null;
  evidence: Evidence[];
  steps_executed: number;
  tool_calls: number;
  duration_ms: number;
}

// --- Phase 4 types -----------------------------------------------------

export type FileKind =
  | "document" | "source_code" | "image" | "audio" | "video"
  | "archive" | "binary" | "other" | "directory";

export type DocumentKind =
  | "pdf" | "docx" | "xlsx" | "pptx" | "txt" | "markdown"
  | "csv" | "json" | "xml" | "html" | "source_code"
  | "archive" | "unknown";

export type SearchMode = "filename" | "content" | "mixed";

export interface SearchRequest {
  query: string;
  mode?: SearchMode;
  limit?: number;
  offset?: number;
  file_kinds?: FileKind[] | null;
  document_kinds?: DocumentKind[] | null;
  extensions?: string[] | null;
  search_root_ids?: number[] | null;
  modified_after?: string | null;
  modified_before?: string | null;
  min_size_bytes?: number | null;
  max_size_bytes?: number | null;
  enable_semantic?: boolean | null;
  snippets?: boolean;
  snippet_chars?: number;
}

export interface SearchSnippet {
  location_label: string | null;
  text: string;
  char_start: number;
  char_end: number;
}

export interface SearchResult {
  path: string;
  filename: string;
  extension: string;
  file_kind: FileKind;
  document_kind: DocumentKind;
  size_bytes: number;
  modified_at: string | null;
  score: number;
  score_parts: Record<string, number>;
  match_reasons: string[];
  snippets: SearchSnippet[];
  indexed: boolean;
  last_indexed_at: string | null;
}

export interface SearchResults {
  query: string;
  mode: SearchMode;
  total: number;
  offset: number;
  limit: number;
  provider: string;
  semantic_used: boolean;
  coverage_complete?: boolean;
  warnings?: string[];
  roots_searched?: string[];
  results: SearchResult[];
}

export interface SearchProviderStatus {
  name: "python" | "everything";
  available: boolean;
  reason: string | null;
  details: Record<string, unknown>;
}

export interface SearchProviderStatusList {
  preferred: string;
  providers: SearchProviderStatus[];
}

export interface DriveInfo {
  path: string;
  label: string | null;
  filesystem: string | null;
  total_bytes: number | null;
  free_bytes: number | null;
  is_removable: boolean;
}

export interface UserFolder {
  kind: string;
  path: string;
  exists: boolean;
}

export interface SearchRoot {
  id: number;
  path: string;
  label: string | null;
  enabled: boolean;
  recursive: boolean;
  follow_symlinks: boolean;
  include_hidden: boolean;
  priority: number;
  include_extensions: string[] | null;
  exclude_directories: string[] | null;
  exclude_extensions: string[] | null;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface SearchRootList {
  items: SearchRoot[];
  total: number;
}

export interface SearchRootCreate {
  path: string;
  label?: string | null;
  enabled?: boolean;
  recursive?: boolean;
  follow_symlinks?: boolean;
  include_hidden?: boolean;
  priority?: number;
  include_extensions?: string[] | null;
  exclude_directories?: string[] | null;
  exclude_extensions?: string[] | null;
  notes?: string | null;
}

export interface SearchRootUpdate {
  label?: string | null;
  enabled?: boolean;
  recursive?: boolean;
  follow_symlinks?: boolean;
  include_hidden?: boolean;
  priority?: number;
  include_extensions?: string[] | null;
  exclude_directories?: string[] | null;
  exclude_extensions?: string[] | null;
  notes?: string | null;
}

export interface DirectoryEntry {
  name: string;
  path: string;
  is_directory: boolean;
  size_bytes: number | null;
  modified_at: string | null;
  file_kind: string | null;
  document_kind: string | null;
}

export interface DirectoryListing {
  path: string;
  entries: DirectoryEntry[];
  total: number;
  truncated: boolean;
}

export interface DocumentSection {
  location_label: string | null;
  text: string;
  char_start: number;
  char_end: number;
}

export interface DocumentRead {
  path: string;
  document_kind: string;
  extraction_status: string;
  truncated: boolean;
  page_count: number | null;
  sheet_count: number | null;
  slide_count: number | null;
  char_count: number;
  word_count: number;
  sections: DocumentSection[];
  error: string | null;
}

export interface CompareResult {
  path_a: string;
  path_b: string;
  length_a: number;
  length_b: number;
  similarity: number;
  common_prefix_chars: number;
  common_suffix_chars: number;
  sample_diffs: string[];
}

export interface IndexSummary {
  total_files: number;
  by_status: Record<string, number>;
  total_chunks: number;
  total_bytes: number;
  search_root_count: number;
  indexing_enabled: boolean;
  watch_enabled: boolean;
}

export interface IndexRun {
  id: number;
  status: string;
  started_at: string;
  finished_at: string | null;
  total_files: number;
  processed_files: number;
  indexed_count: number;
  skipped_count: number;
  failed_count: number;
  deleted_count: number;
  total_bytes: number;
  processed_bytes: number;
  chunks_written: number;
  current_path: string | null;
  cancel_requested: boolean;
  error: string | null;
}

export interface IndexRunList {
  items: IndexRun[];
  total: number;
}

export interface KnowledgeStatus {
  running: boolean;
  current_run: IndexRun | null;
  latest_run: IndexRun | null;
  is_active: boolean;
}

export interface SupportedFormats {
  document_kinds: string[];
  file_kinds: string[];
}

export interface IndexStartRequest {
  search_root_ids?: number[] | null;
  rebuild?: boolean;
}

export interface IndexCancelResponse {
  cancelled: boolean;
  run_id: number | null;
}

// --- Phase 5: browser --------------------------------------------------

export type TabState =
  | "loading" | "ready" | "navigating" | "error" | "auth_required" | "closed";

export type ElementRole =
  | "link" | "button" | "input" | "textbox" | "combobox" | "checkbox"
  | "radio" | "tab" | "menuitem" | "option" | "other";

export interface ElementInfo {
  index: number;
  occurrence: number;
  role: ElementRole;
  tag: string;
  name: string;
  aria_label: string;
  placeholder: string;
  input_type: string | null;
  href: string | null;
  disabled: boolean;
  checked: boolean;
  visible: boolean;
  box: Record<string, number> | null;
}

export interface PageObservation {
  observation_id: string;
  tab_id: string;
  url: string;
  title: string;
  visible_text: string;
  elements: ElementInfo[];
  captured_at: string;
  truncated_elements: boolean;
  truncated_text: boolean;
  is_authenticated: boolean | null;
}

export interface TabInfo {
  tab_id: string;
  url: string;
  title: string;
  state: TabState;
  is_active: boolean;
  created_at: string;
  last_observation_id: string | null;
}

export interface ActionResult {
  ok: boolean;
  action: string;
  message: string;
  tab_id: string | null;
  observation: PageObservation | null;
  error_code: string | null;
}

export type DownloadStatus = "pending" | "approved" | "saved" | "denied" | "failed";

export interface DownloadRecord {
  download_id: string;
  tab_id: string | null;
  url: string;
  suggested_filename: string;
  saved_path: string | null;
  size_bytes: number | null;
  approved: boolean;
  status: DownloadStatus;
  error_message: string | null;
  created_at: string;
}

export interface BrowserAvailability {
  available: boolean;
  reason: string | null;
  browser_version: string | null;
  channel: string | null;
  headless_default: boolean;
  details: Record<string, unknown>;
}

export interface BrowserSession {
  id: number;
  public_id: string;
  label: string | null;
  profile_name: string;
  channel: string | null;
  headless: boolean;
  user_agent: string | null;
  started_at: string;
  last_active_at: string;
  closed_at: string | null;
  exit_reason: string | null;
  initial_url: string | null;
  is_live: boolean;
  tabs: TabInfo[];
  active_tab_id: string | null;
}

export interface BrowserSessionList {
  items: BrowserSession[];
  total: number;
}

export interface BrowserSessionCreate {
  label?: string | null;
  profile_name?: string;
  headless?: boolean | null;
  channel?: string | null;
  initial_url?: string | null;
}

export interface BrowserTabList {
  session_id: string;
  items: TabInfo[];
  total: number;
  active_tab_id: string | null;
}

export interface ObserveResponse {
  observation: PageObservation;
}

export interface ScreenshotResponse {
  tab_id: string;
  mime: string;
  data_base64: string;
  truncated: boolean;
  size_bytes: number;
}

export interface DownloadList {
  session_id: string;
  items: DownloadRecord[];
  total: number;
}

// --- Phase 6: integrations ---------------------------------------------

export type IntegrationProviderName =
  | "gmail"
  | "outlook"
  | "gdrive"
  | "google_calendar"
  | "outlook_calendar";

export type IntegrationCategory = "email" | "drive" | "calendar";

export type IntegrationStatusValue =
  | "disconnected" | "connected" | "needs_reauth" | "error";

export type IntegrationAuthKind = "api" | "browser";

export type IntegrationCapability =
  | "email_search" | "email_read" | "email_attachments" | "email_open"
  | "drive_search" | "drive_read" | "drive_download"
  | "calendar_read" | "calendar_details";

export type IntegrationItemType = "email" | "file" | "event";

export interface ConnectionInstructions {
  provider: IntegrationProviderName;
  display_name: string;
  category: IntegrationCategory;
  requires_configuration: boolean;
  configuration_hint: string | null;
  requires_authorization: boolean;
  authorization_hint: string | null;
  supported_auth_kinds: IntegrationAuthKind[];
  capabilities: IntegrationCapability[];
  available_now: boolean;
  unavailable_reason: string | null;
}

export interface IntegrationProviderList {
  items: ConnectionInstructions[];
  total: number;
}

export interface IntegrationAccount {
  id: number;
  provider: IntegrationProviderName;
  account_key: string;
  display_name: string | null;
  email: string | null;
  avatar_url: string | null;
  status: IntegrationStatusValue;
  auth_kind: IntegrationAuthKind;
  scopes: string[];
  token_expires_at: string | null;
  last_refresh_at: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface AccountList {
  items: IntegrationAccount[];
  total: number;
}

export interface OAuthStartResponse {
  provider: IntegrationProviderName;
  authorization_url: string;
  state: string;
  redirect_uri: string;
  expires_in_seconds: number;
}

export interface CredentialBackendStatus {
  available: boolean;
  backend_name: string;
  reason: string | null;
}

export interface IntegrationSearchRequest {
  provider: IntegrationProviderName;
  account_id?: number | null;
  query?: string | null;
  limit?: number;
  page_token?: string | null;
  from_?: string | null;
  to?: string | null;
  subject?: string | null;
  has_attachments?: boolean | null;
  after?: string | null;
  before?: string | null;
  mime_types?: string[] | null;
  file_extensions?: string[] | null;
  modified_after?: string | null;
  modified_before?: string | null;
  time_min?: string | null;
  time_max?: string | null;
  calendar_id?: string | null;
  raw_query?: string | null;
}

export type RetrievalStatus = "api" | "browser" | "partial";

export interface IntegrationHit {
  provider: IntegrationProviderName;
  account_key: string;
  item_id: string;
  item_type: IntegrationItemType;
  title: string;
  snippet: string;
  sender: string | null;
  recipients: string[];
  received_at: string | null;
  modified_at: string | null;
  url: string | null;
  has_attachments: boolean;
  attachment_count: number;
  metadata: Record<string, unknown>;
  match_reasons: string[];
  retrieval_status: RetrievalStatus;
}

export interface IntegrationSearchResults {
  provider: IntegrationProviderName;
  account_key: string;
  query: string | null;
  total: number;
  next_page_token: string | null;
  hits: IntegrationHit[];
}

export interface AttachmentRef {
  item_id: string;
  attachment_id: string;
  filename: string;
  mime_type: string | null;
  size_bytes: number | null;
  is_inline: boolean;
}

export interface IntegrationAttachmentList {
  provider: IntegrationProviderName;
  item_id: string;
  items: AttachmentRef[];
  total: number;
}

export interface DownloadResult {
  provider: IntegrationProviderName;
  account_key: string;
  item_id: string;
  attachment_id: string;
  filename: string;
  local_path: string;
  size_bytes: number;
  content_hash: string | null;
  parent_title: string | null;
  parent_url: string | null;
  extraction_status: string;
  extracted_text: string;
  extracted_char_count: number;
  extracted_word_count: number;
  extracted_sections: number;
  document_kind: string;
  truncated: boolean;
  extraction_error: string | null;
  deduped: boolean;
}
// Request types mirror the backend's browser and inference schemas.
export interface CancelResponse { cancelled: boolean; request_id: string; }
export interface NavigateRequest { tab_id: string; url: string; wait_until?: string | null; }
export interface ClickRequest { tab_id: string; observation_id: string; element_index: number; }
export interface FillRequest extends ClickRequest { value: string; }
export interface SelectRequest extends ClickRequest { value: string; }
export interface PressKeyRequest { tab_id: string; key: string; }
export interface ScrollRequest { tab_id: string; direction?: string; amount_px?: number; }

export interface DesktopHelperResult {
  title: string;
  launched: boolean;
  handle: number;
  message: string;
}
export interface DesktopOcrDiagnostic {
  passed: boolean;
  message: string;
  text: string;
  regions: number;
  average_confidence: number | null;
  language: string;
}
