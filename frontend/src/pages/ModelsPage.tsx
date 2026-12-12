import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, RefreshCw } from "lucide-react";
import {
  useModelPreferences,
  useModels,
  useProviderConfig,
  useProviderStatus,
  useRefreshModels,
  useRuntimeInfo,
  useSetActiveModel,
  useUpdateModelPreferences,
  useUpdateProviderConfig,
} from "../api/queries";
import { Badge, type BadgeTone } from "../components/primitives/Badge";
import { Button } from "../components/primitives/Button";
import { Card } from "../components/primitives/Card";
import { EmptyState } from "../components/primitives/EmptyState";
import { Input } from "../components/primitives/Input";
import { Spinner } from "../components/primitives/Spinner";
import { notify } from "../lib/notify";
import type { ModelMetadata } from "../api/types";

function capTone(value: boolean | null): BadgeTone {
  if (value === true) return "success";
  if (value === false) return "neutral";
  return "warning";
}

function capLabel(name: string, value: boolean | null): string {
  if (value === true) return name;
  if (value === false) return `no ${name}`;
  return `${name}?`;
}

function ModelRow({
  model,
  isActive,
  onSelect,
  isSelecting,
}: {
  model: ModelMetadata;
  isActive: boolean;
  onSelect: () => void;
  isSelecting: boolean;
}) {
  return (
    <div className="border border-border rounded-md p-3 space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="font-mono text-sm break-all">{model.name}</div>
          <div className="text-xs text-fg-muted mt-0.5 space-x-2">
            {model.family ? <span>{model.family}</span> : null}
            {model.parameter_size ? <span>{model.parameter_size}</span> : null}
            {model.quantization ? <span>{model.quantization}</span> : null}
            {model.size_bytes ? (
              <span>
                {(model.size_bytes / (1024 ** 3)).toFixed(2)} GiB
              </span>
            ) : null}
            {model.context_length ? (
              <span>ctx {model.context_length}</span>
            ) : null}
          </div>
        </div>
        <div className="shrink-0">
          {isActive ? (
            <Badge tone="success">active</Badge>
          ) : (
            <Button
              size="sm"
              variant="secondary"
              onClick={onSelect}
              loading={isSelecting}
            >
              Use
            </Button>
          )}
        </div>
      </div>
      <div className="flex gap-1 flex-wrap">
        <Badge tone={capTone(model.capabilities.text_generation)}>
          {capLabel("text", model.capabilities.text_generation)}
        </Badge>
        <Badge tone={capTone(model.capabilities.streaming)}>
          {capLabel("streaming", model.capabilities.streaming)}
        </Badge>
        <Badge tone={capTone(model.capabilities.tool_calling)}>
          {capLabel("tools", model.capabilities.tool_calling)}
        </Badge>
        <Badge tone={capTone(model.capabilities.structured_output)}>
          {capLabel("json", model.capabilities.structured_output)}
        </Badge>
        <Badge tone={capTone(model.capabilities.vision)}>
          {capLabel("vision", model.capabilities.vision)}
        </Badge>
        <Badge tone={capTone(model.capabilities.embeddings)}>
          {capLabel("embeddings", model.capabilities.embeddings)}
        </Badge>
      </div>
      {model.capabilities.known_limitations.length > 0 ? (
        <p className="text-xs text-warning">
          {model.capabilities.known_limitations.join("; ")}
        </p>
      ) : null}
    </div>
  );
}

export default function ModelsPage() {
  const modelsQuery = useModels();
  const statusQuery = useProviderStatus();
  const prefsQuery = useModelPreferences();
  const configQuery = useProviderConfig();
  const runtimeQuery = useRuntimeInfo();
  const refresh = useRefreshModels();
  const setActive = useSetActiveModel();
  const updatePrefs = useUpdateModelPreferences();
  const updateConfig = useUpdateProviderConfig();

  const [temperature, setTemperature] = useState("");
  const [contextLength, setContextLength] = useState("");
  const [outputLimit, setOutputLimit] = useState("");
  const [keepAlive, setKeepAlive] = useState("");
  const [concurrency, setConcurrency] = useState("");

  useEffect(() => {
    if (!prefsQuery.data) return;
    setTemperature(
      prefsQuery.data.temperature !== null
        ? String(prefsQuery.data.temperature)
        : "",
    );
    setContextLength(
      prefsQuery.data.context_length !== null
        ? String(prefsQuery.data.context_length)
        : "",
    );
    setOutputLimit(
      prefsQuery.data.output_limit !== null
        ? String(prefsQuery.data.output_limit)
        : "",
    );
    setKeepAlive(prefsQuery.data.keep_alive ?? "");
  }, [prefsQuery.data]);

  useEffect(() => {
    if (!configQuery.data) return;
    setConcurrency(String(configQuery.data.concurrency_limit));
  }, [configQuery.data]);

  const activeModel = prefsQuery.data?.chat_model ?? null;
  const models = modelsQuery.data?.models ?? [];

  const handleRefresh = async () => {
    try {
      await refresh.mutateAsync();
      notify.success("Model list refreshed.");
    } catch (err) {
      notify.error(
        err instanceof Error ? err.message : "Failed to refresh models.",
      );
    }
  };

  const handleSelect = async (name: string) => {
    try {
      await setActive.mutateAsync(name);
      notify.success(`Active model set to ${name}.`);
    } catch (err) {
      notify.error(
        err instanceof Error ? err.message : "Failed to set active model.",
      );
    }
  };

  const savePrefs = async () => {
    try {
      await updatePrefs.mutateAsync({
        temperature: temperature ? Number.parseFloat(temperature) : null,
        context_length: contextLength
          ? Number.parseInt(contextLength, 10)
          : null,
        output_limit: outputLimit ? Number.parseInt(outputLimit, 10) : null,
        keep_alive: keepAlive || null,
      });
      notify.success("Model preferences saved.");
    } catch (err) {
      notify.error(
        err instanceof Error ? err.message : "Failed to save preferences.",
      );
    }
  };

  const saveConfig = async () => {
    const value = Number.parseInt(concurrency, 10);
    if (Number.isNaN(value) || value < 1 || value > 16) {
      notify.error("Concurrency limit must be between 1 and 16.");
      return;
    }
    try {
      await updateConfig.mutateAsync({ concurrency_limit: value });
      notify.success("Provider configuration saved.");
    } catch (err) {
      notify.error(
        err instanceof Error ? err.message : "Failed to save provider config.",
      );
    }
  };

  const status = statusQuery.data;
  const reachable = status?.reachable === true;

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Models</h1>
        <p className="text-sm text-fg-muted">
          Local model provider configuration. All values are read from the running
          Ollama service and the local database — no metrics are fabricated.
        </p>
      </header>

      {/* Provider status */}
      <Card className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {statusQuery.isLoading ? (
              <Spinner label="Checking Ollama…" />
            ) : reachable ? (
              <>
                <CheckCircle2 size={16} className="text-success" />
                <span className="text-sm">
                  Ollama reachable
                  {status?.version ? ` · v${status.version}` : ""}
                </span>
              </>
            ) : (
              <>
                <AlertCircle size={16} className="text-danger" />
                <span className="text-sm text-danger">
                  Ollama unreachable
                  {status?.error_code ? ` (${status.error_code})` : ""}
                </span>
              </>
            )}
          </div>
          <Button
            size="sm"
            variant="secondary"
            onClick={handleRefresh}
            loading={refresh.isPending}
          >
            <RefreshCw size={14} /> Refresh
          </Button>
        </div>
        {status?.error_message ? (
          <p className="text-xs text-fg-muted">{status.error_message}</p>
        ) : null}
        <p className="text-xs text-fg-muted">
          Endpoint: {configQuery.data?.base_url ?? "(default from .env)"}
        </p>
      </Card>

      {/* Installed models */}
      <Card className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold">Installed models</h2>
          {modelsQuery.data ? (
            <span className="text-xs text-fg-muted">
              source: {modelsQuery.data.source}
              {modelsQuery.data.discovered_at
                ? ` · ${new Date(
                    modelsQuery.data.discovered_at,
                  ).toLocaleString()}`
                : ""}
            </span>
          ) : null}
        </div>

        {modelsQuery.isLoading ? <Spinner /> : null}
        {modelsQuery.isError ? (
          <p className="text-sm text-danger">
            {modelsQuery.error instanceof Error
              ? modelsQuery.error.message
              : "Failed to load models."}
          </p>
        ) : null}

        {!modelsQuery.isLoading && models.length === 0 && !modelsQuery.isError ? (
          <EmptyState
            title="No models installed"
            body="Run `ollama pull <model>` in a terminal, then press Refresh. PersonalOS AI never downloads models automatically."
          />
        ) : null}

        {models.length > 0 ? (
          <div className="space-y-2">
            {models.map((model) => (
              <ModelRow
                key={model.name}
                model={model}
                isActive={activeModel === model.name}
                onSelect={() => handleSelect(model.name)}
                isSelecting={
                  setActive.isPending &&
                  setActive.variables === model.name
                }
              />
            ))}
          </div>
        ) : null}
      </Card>

      {/* Preferences */}
      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">Generation defaults</h2>
        <p className="text-xs text-fg-muted">
          Leave a field blank to use the application default. Chat requests can
          override these per-call.
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label className="text-sm font-medium block mb-1">Temperature</label>
            <Input
              type="number"
              step="0.05"
              min="0"
              max="2"
              value={temperature}
              onChange={(e) => setTemperature(e.target.value)}
              placeholder="e.g. 0.7"
            />
          </div>
          <div>
            <label className="text-sm font-medium block mb-1">
              Context length
            </label>
            <Input
              type="number"
              step="1"
              min="256"
              max="131072"
              value={contextLength}
              onChange={(e) => setContextLength(e.target.value)}
              placeholder="e.g. 4096"
            />
          </div>
          <div>
            <label className="text-sm font-medium block mb-1">
              Output limit
            </label>
            <Input
              type="number"
              step="1"
              min="1"
              max="32768"
              value={outputLimit}
              onChange={(e) => setOutputLimit(e.target.value)}
              placeholder="e.g. 1024"
            />
          </div>
          <div>
            <label className="text-sm font-medium block mb-1">Keep-alive</label>
            <Input
              value={keepAlive}
              onChange={(e) => setKeepAlive(e.target.value)}
              placeholder="e.g. 5m, -1"
            />
          </div>
        </div>
        <div className="flex justify-end">
          <Button
            variant="primary"
            onClick={savePrefs}
            loading={updatePrefs.isPending}
          >
            Save preferences
          </Button>
        </div>
      </Card>

      {/* Provider config */}
      <Card className="space-y-3">
        <h2 className="text-sm font-semibold">Provider configuration</h2>
        <div>
          <label className="text-sm font-medium block mb-1">
            Concurrency limit (1–16)
          </label>
          <Input
            type="number"
            step="1"
            min="1"
            max="16"
            value={concurrency}
            onChange={(e) => setConcurrency(e.target.value)}
          />
          <p className="text-xs text-fg-muted mt-1">
            Default is 1 to protect a 16 GB CPU-only laptop. Do not raise unless you
            have headroom.
          </p>
        </div>
        <div className="flex justify-end">
          <Button
            variant="primary"
            onClick={saveConfig}
            loading={updateConfig.isPending}
          >
            Save configuration
          </Button>
        </div>
      </Card>

      {/* Runtime info */}
      <Card className="space-y-2">
        <h2 className="text-sm font-semibold">Runtime</h2>
        {runtimeQuery.isLoading ? <Spinner /> : null}
        {runtimeQuery.isError ? (
          <p className="text-sm text-danger">
            {runtimeQuery.error instanceof Error
              ? runtimeQuery.error.message
              : "Failed to load runtime info."}
          </p>
        ) : null}
        {runtimeQuery.data ? (
          <div className="text-xs font-mono text-fg-muted space-y-1">
            <div>
              active inference:{" "}
              {runtimeQuery.data.active_inference["ollama"] ?? 0}
            </div>
            <div>
              concurrency limit:{" "}
              {runtimeQuery.data.concurrency_limit["ollama"] ?? "?"}
            </div>
            <div>
              pending cancellations:{" "}
              {runtimeQuery.data.pending_cancellations}
            </div>
            <div>
              last discovery:{" "}
              {runtimeQuery.data.last_discovery_at["ollama"] ?? "never"}
            </div>
          </div>
        ) : null}
      </Card>
    </div>
  );
}