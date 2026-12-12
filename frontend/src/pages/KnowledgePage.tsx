import { useState } from "react";
import { Plus } from "lucide-react";
import {
  useDeleteSearchRoot,
  useIndexRuns,
  useKnowledgeStatus,
  useKnowledgeSummary,
  useSearchProviders,
  useSearchRoots,
  useStartIndexing,
  useCancelIndexing,
  useSupportedFormats,
  useUpdateSearchRoot,
} from "../api/queries";
import { AddSearchRootDialog } from "../components/knowledge/AddSearchRootDialog";
import { IndexRunsTable } from "../components/knowledge/IndexRunsTable";
import { IndexStatusCard } from "../components/knowledge/IndexStatusCard";
import { SearchRootCard } from "../components/knowledge/SearchRootCard";
import { Badge } from "../components/primitives/Badge";
import { Button } from "../components/primitives/Button";
import { Card } from "../components/primitives/Card";
import { EmptyState } from "../components/primitives/EmptyState";
import { Spinner } from "../components/primitives/Spinner";
import { notify } from "../lib/notify";

function humanBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export default function KnowledgePage() {
  const summary = useKnowledgeSummary();
  const status = useKnowledgeStatus();
  const runs = useIndexRuns(20);
  const roots = useSearchRoots();
  const formats = useSupportedFormats();
  const providers = useSearchProviders();

  const start = useStartIndexing();
  const cancel = useCancelIndexing();
  const updateRoot = useUpdateSearchRoot();
  const deleteRoot = useDeleteSearchRoot();

  const [dialogOpen, setDialogOpen] = useState(false);

  const handleStart = async (rebuild: boolean = false) => {
    try {
      await start.mutateAsync({ rebuild });
      notify.success(rebuild ? "Rebuild started." : "Indexing started.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to start indexing.");
    }
  };

  const handleCancel = async () => {
    try {
      await cancel.mutateAsync();
      notify.info("Cancellation requested.");
    } catch (err) {
      notify.error(
        err instanceof Error ? err.message : "Failed to cancel indexing.",
      );
    }
  };

  const handleToggleRoot = async (rootId: number, enabled: boolean) => {
    try {
      await updateRoot.mutateAsync({ rootId, changes: { enabled } });
      notify.success(enabled ? "Root enabled." : "Root disabled.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to update root.");
    }
  };

  const handleDeleteRoot = async (rootId: number, label: string) => {
    if (!window.confirm(`Remove search root "${label}"? This deletes its indexed data.`)) {
      return;
    }
    try {
      await deleteRoot.mutateAsync(rootId);
      notify.success("Search root removed.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to delete root.");
    }
  };

  const summaryData = summary.data;

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Knowledge</h1>
        <p className="text-sm text-fg-muted">
          Manage search roots and index your local files. Everything stays on this
          machine; the index is stored in the app database.
        </p>
      </header>

      {/* Summary */}
      <Card className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">Overview</h2>
          {providers.data ? (
            <Badge tone="info">
              search provider: {providers.data.providers.find(
                (p) => p.name === providers.data?.preferred,
              )?.name ?? providers.data.preferred}
            </Badge>
          ) : null}
        </div>
        {summary.isLoading ? <Spinner /> : null}
        {summary.isError ? (
          <p className="text-sm text-danger">
            {summary.error instanceof Error
              ? summary.error.message
              : "Failed to load summary."}
          </p>
        ) : null}
        {summaryData ? (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
            <div>
              <div className="text-fg-muted">Files</div>
              <div className="text-base font-semibold">
                {summaryData.total_files}
              </div>
            </div>
            <div>
              <div className="text-fg-muted">Chunks</div>
              <div className="text-base font-semibold">
                {summaryData.total_chunks}
              </div>
            </div>
            <div>
              <div className="text-fg-muted">Indexed bytes</div>
              <div className="text-base font-semibold">
                {humanBytes(summaryData.total_bytes)}
              </div>
            </div>
            <div>
              <div className="text-fg-muted">Search roots</div>
              <div className="text-base font-semibold">
                {summaryData.search_root_count}
              </div>
            </div>
          </div>
        ) : null}
        {summaryData ? (
          <div className="flex flex-wrap gap-1 text-xs">
            {Object.entries(summaryData.by_status).map(([k, v]) => (
              <Badge key={k} tone={k === "indexed" ? "success" : "neutral"}>
                {k}: {v}
              </Badge>
            ))}
          </div>
        ) : null}
        {summaryData && !summaryData.indexing_enabled ? (
          <p className="text-xs text-warning">
            Indexing is disabled in this environment. Set
            <code className="mx-1 font-mono">PERSONALOS_INDEXING_ENABLED=true</code>
            to enable.
          </p>
        ) : null}
      </Card>

      {/* Status */}
      <IndexStatusCard
        status={status.data}
        isLoading={status.isLoading}
        isError={status.isError}
        errorMessage={
          status.error instanceof Error ? status.error.message : undefined
        }
        isStarting={start.isPending}
        isCancelling={cancel.isPending}
        onStart={handleStart}
        onCancel={handleCancel}
        onRefresh={() => {
          status.refetch();
          runs.refetch();
          summary.refetch();
        }}
        isRefreshing={status.isFetching}
      />

      {/* Search roots */}
      <Card className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold">Search roots</h2>
          <Button
            size="sm"
            variant="primary"
            onClick={() => setDialogOpen(true)}
          >
            <Plus size={12} /> Add root
          </Button>
        </div>
        <p className="text-xs text-fg-muted">
          Roots must live under an approved root configured in
          <code className="mx-1 font-mono">.env</code>. Removing a root deletes
          its indexed data but leaves the files on disk untouched.
        </p>
        {roots.isLoading ? <Spinner /> : null}
        {roots.isError ? (
          <p className="text-sm text-danger">
            {roots.error instanceof Error
              ? roots.error.message
              : "Failed to load search roots."}
          </p>
        ) : null}
        {roots.data?.items.length === 0 ? (
          <EmptyState
            title="No search roots yet"
            body="Add a root to begin indexing. If you skip this step, the app auto-populates from the approved roots on first index pass."
          />
        ) : null}
        <div className="space-y-2">
          {roots.data?.items.map((root) => (
            <SearchRootCard
              key={root.id}
              root={root}
              onToggleEnabled={() =>
                handleToggleRoot(root.id, !root.enabled)
              }
              onDelete={() =>
                handleDeleteRoot(root.id, root.label || root.path)
              }
              isToggling={
                updateRoot.isPending &&
                updateRoot.variables?.rootId === root.id
              }
              isDeleting={
                deleteRoot.isPending &&
                deleteRoot.variables === root.id
              }
            />
          ))}
        </div>
      </Card>

      {/* Formats */}
      <Card className="space-y-2">
        <h2 className="text-sm font-semibold">Supported formats</h2>
        <p className="text-xs text-fg-muted">
          Only formats whose extractor library is installed appear here. Missing
          libraries degrade to filename-only indexing for those extensions.
        </p>
        {formats.isLoading ? <Spinner /> : null}
        {formats.isError ? (
          <p className="text-sm text-danger">
            {formats.error instanceof Error
              ? formats.error.message
              : "Failed to load formats."}
          </p>
        ) : null}
        {formats.data ? (
          <div className="space-y-2 text-xs">
            <div>
              <span className="text-fg-muted block mb-1">Document kinds</span>
              <div className="flex flex-wrap gap-1">
                {formats.data.document_kinds.map((kind) => (
                  <Badge key={kind} tone="info">
                    {kind}
                  </Badge>
                ))}
              </div>
            </div>
            <div>
              <span className="text-fg-muted block mb-1">File kinds</span>
              <div className="flex flex-wrap gap-1">
                {formats.data.file_kinds.map((kind) => (
                  <Badge key={kind} tone="neutral">
                    {kind}
                  </Badge>
                ))}
              </div>
            </div>
          </div>
        ) : null}
      </Card>

      {/* Provider status */}
      <Card className="space-y-2">
        <h2 className="text-sm font-semibold">Search providers</h2>
        {providers.isLoading ? <Spinner /> : null}
        {providers.data ? (
          <div className="space-y-2">
            <p className="text-xs text-fg-muted">
              Preferred: <code className="font-mono">{providers.data.preferred}</code>
            </p>
            {providers.data.providers.map((provider) => (
              <div
                key={provider.name}
                className="flex items-center justify-between gap-2 text-xs border border-border rounded p-2"
              >
                <span className="font-mono">{provider.name}</span>
                <Badge tone={provider.available ? "success" : "neutral"}>
                  {provider.available ? "available" : "unavailable"}
                </Badge>
                {provider.reason ? (
                  <span className="text-fg-muted">{provider.reason}</span>
                ) : null}
              </div>
            ))}
          </div>
        ) : null}
      </Card>

      {/* Runs */}
      <IndexRunsTable
        runs={runs.data?.items}
        isLoading={runs.isLoading}
        isError={runs.isError}
        errorMessage={
          runs.error instanceof Error ? runs.error.message : undefined
        }
      />

      <AddSearchRootDialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
      />
    </div>
  );
}