import { useEffect, useState } from "react";
import {
  useInfo,
  useResetSettings,
  useUpdateSettings,
  useUserSettings,
} from "../api/queries";
import { apiClient } from "../api/client";
import { notify } from "../lib/notify";
import { Button } from "../components/primitives/Button";
import { Card } from "../components/primitives/Card";
import { Input } from "../components/primitives/Input";
import { Select } from "../components/primitives/Select";
import { Spinner } from "../components/primitives/Spinner";
import { useThemeStore, type ThemeMode } from "../store/theme";

export default function SettingsPage() {
  const { data, isLoading, isError, error } = useUserSettings();
  const update = useUpdateSettings();
  const reset = useResetSettings();
  const info = useInfo();
  const setThemeMode = useThemeStore((s) => s.setMode);

  const [theme, setTheme] = useState<ThemeMode>("system");
  const [temperature, setTemperature] = useState("0.7");
  const [contextLength, setContextLength] = useState("4096");
  const [activeModel, setActiveModel] = useState("");
  const [scopes, setScopes] = useState("");

  useEffect(() => {
    if (!data) return;
    setTheme(data.theme);
    setTemperature(String(data.temperature));
    setContextLength(String(data.context_length));
    setActiveModel(data.active_model ?? "");
    setScopes(data.selected_search_scopes.join(", "));
  }, [data]);

  const save = async () => {
    const tempNum = Number.parseFloat(temperature);
    const ctxNum = Number.parseInt(contextLength, 10);

    if (Number.isNaN(tempNum) || tempNum < 0 || tempNum > 2) {
      notify.error("Temperature must be a number between 0 and 2.");
      return;
    }
    if (Number.isNaN(ctxNum) || ctxNum < 512 || ctxNum > 131072) {
      notify.error("Context length must be an integer between 512 and 131072.");
      return;
    }

    try {
      await update.mutateAsync({
        theme,
        temperature: tempNum,
        context_length: ctxNum,
        active_model: activeModel.trim() ? activeModel.trim() : null,
        selected_search_scopes: scopes
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setThemeMode(theme);
      notify.success("Settings saved.");
    } catch (err) {
      notify.error(
        err instanceof Error ? err.message : "Failed to save settings.",
      );
    }
  };

  const doReset = async () => {
    if (!window.confirm("Reset all user settings to defaults?")) return;
    try {
      const result = await reset.mutateAsync();
      setThemeMode(result.theme);
      notify.success("Settings reset.");
    } catch (err) {
      notify.error(
        err instanceof Error ? err.message : "Failed to reset settings.",
      );
    }
  };

  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Settings</h1>
        <p className="text-sm text-fg-muted">
          User preferences are stored in SQLite and merged with environment defaults.
          Environment-driven settings (ports, paths, allowed origins) are read-only
          and configured via{" "}
          <code className="font-mono text-xs">.env</code>.
        </p>
      </header>

      {isLoading ? <Spinner /> : null}
      {isError ? (
        <Card className="border-danger/40">
          <p className="text-sm text-danger">
            {error instanceof Error ? error.message : "Failed to load settings."}
          </p>
        </Card>
      ) : null}

      {data ? (
        <Card className="space-y-4">
          <div>
            <label className="text-sm font-medium block mb-1">Theme</label>
            <Select
              value={theme}
              onChange={(e) => setTheme(e.target.value as ThemeMode)}
            >
              <option value="system">System</option>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </Select>
          </div>

          <div>
            <label className="text-sm font-medium block mb-1">Active model</label>
            <Input
              value={activeModel}
              onChange={(e) => setActiveModel(e.target.value)}
              placeholder="e.g. qwen3:4b (leave blank for auto-detect)"
            />
            <p className="text-xs text-fg-muted mt-1">
              Model discovery arrives in Phase 2. This value is stored and will be
              used once Ollama integration lands.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-sm font-medium block mb-1">
                Temperature
              </label>
              <Input
                type="number"
                step="0.05"
                min="0"
                max="2"
                value={temperature}
                onChange={(e) => setTemperature(e.target.value)}
              />
            </div>
            <div>
              <label className="text-sm font-medium block mb-1">
                Context length
              </label>
              <Input
                type="number"
                step="1"
                min="512"
                max="131072"
                value={contextLength}
                onChange={(e) => setContextLength(e.target.value)}
              />
            </div>
          </div>

          <div>
            <label className="text-sm font-medium block mb-1">
              Preferred search scopes (comma-separated)
            </label>
            <Input
              value={scopes}
              onChange={(e) => setScopes(e.target.value)}
              placeholder="local_files, gmail, outlook, drive"
            />
          </div>

          <div className="flex justify-between pt-3 border-t border-border">
            <Button variant="ghost" onClick={doReset} loading={reset.isPending}>
              Reset to defaults
            </Button>
            <Button variant="primary" onClick={save} loading={update.isPending}>
              Save
            </Button>
          </div>
        </Card>
      ) : null}

      <Card className="space-y-1">
        <h2 className="text-sm font-semibold mb-2">Runtime (read-only)</h2>
        {info.isLoading ? <Spinner /> : null}
        {info.isError ? (
          <p className="text-sm text-danger">
            {info.error instanceof Error
              ? info.error.message
              : "Failed to load runtime info."}
          </p>
        ) : null}
        {info.data ? (
          <div className="text-xs space-y-1 font-mono text-fg-muted">
            <div>name: {info.data.name}</div>
            <div>version: {info.data.version}</div>
            <div>environment: {info.data.environment}</div>
            <div>data_dir: {info.data.data_dir}</div>
            <div>database: {info.data.database_path}</div>
            <div>
              backend: http://{info.data.host}:{info.data.port}
            </div>
            <div>api client: {apiClient.baseUrl}</div>
          </div>
        ) : null}
      </Card>
    </div>
  );
}