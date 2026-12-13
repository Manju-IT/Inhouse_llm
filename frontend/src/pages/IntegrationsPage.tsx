import { useMemo, useState } from "react";
import { AlertTriangle, Plug } from "lucide-react";
import {
  useCapabilities,
  useIntegrationAccounts,
  useIntegrationProviders,
} from "../api/queries";
import { ConnectFlow } from "../components/integrations/ConnectFlow";
import { CredentialBackendStatus } from "../components/integrations/CredentialBackendStatus";
import { ProviderCard } from "../components/integrations/ProviderCard";
import { Badge } from "../components/primitives/Badge";
import { Card } from "../components/primitives/Card";
import { EmptyState } from "../components/primitives/EmptyState";
import { Spinner } from "../components/primitives/Spinner";
import type { IntegrationProviderName } from "../api/types";

const PROVIDER_ORDER: IntegrationProviderName[] = [
  "gmail",
  "outlook",
  "gdrive",
  "google_calendar",
  "outlook_calendar",
];

export default function IntegrationsPage() {
  const capabilities = useCapabilities();
  const providersQuery = useIntegrationProviders();
  const accountsQuery = useIntegrationAccounts();

  const [connectProvider, setConnectProvider] = useState<IntegrationProviderName | null>(null);

  const accountsByProvider = useMemo(() => {
    const map: Record<string, typeof accountsQuery.data extends infer T
      ? T extends { items: infer I } ? I : never
      : never> = {};
    const items = accountsQuery.data?.items ?? [];
    const grouped: Record<string, typeof items> = {};
    for (const account of items) {
      if (!grouped[account.provider]) grouped[account.provider] = [];
      grouped[account.provider].push(account);
    }
    return grouped;
  }, [accountsQuery.data]);

  const providers = providersQuery.data?.items ?? [];
  const sortedProviders = useMemo(() => {
    const byName = new Map(providers.map((p) => [p.provider, p]));
    const ordered = PROVIDER_ORDER.map((name) => byName.get(name)).filter(
      (p): p is (typeof providers)[number] => p !== undefined,
    );
    // Include any providers not in the ordering list (future additions).
    for (const p of providers) {
      if (!PROVIDER_ORDER.includes(p.provider)) {
        ordered.push(p);
      }
    }
    return ordered;
  }, [providers]);

  const connectProviderInfo = providers.find((p) => p.provider === connectProvider);

  const featureEnabled = capabilities.data?.features !== undefined
    ? true // we infer enablement from the presence of a successful response
    : false;

  const isLoading = providersQuery.isLoading || accountsQuery.isLoading;
  const isError = providersQuery.isError || accountsQuery.isError;
  const errorMessage = (() => {
    const e = providersQuery.error ?? accountsQuery.error;
    if (!e) return null;
    return e instanceof Error ? e.message : String(e);
  })();

  return (
    <div className="max-w-4xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Integrations</h1>
        <p className="text-sm text-fg-muted">
          Connect your email, cloud drive, and calendar accounts. OAuth
          tokens are stored in Windows Credential Manager; no secret
          material is written to the database or exposed to the agent.
        </p>
      </header>

      <CredentialBackendStatus />

      {isLoading ? <Spinner label="Loading providers…" /> : null}

      {isError ? (
        <Card className="border-danger/40 space-y-2">
          <div className="flex items-center gap-2">
            <AlertTriangle size={16} className="text-danger" />
            <h2 className="font-semibold">Integrations unavailable</h2>
          </div>
          <p className="text-sm text-fg-muted">{errorMessage}</p>
          <p className="text-xs text-fg-muted">
            If the feature is disabled, set{" "}
            <code className="font-mono">
              PERSONALOS_INTEGRATIONS_ENABLED=true
            </code>{" "}
            in <code className="font-mono">backend/.env</code> and restart
            the backend.
          </p>
        </Card>
      ) : null}

      {!isLoading && !isError && sortedProviders.length === 0 ? (
        <EmptyState
          title="No providers configured"
          body="No integration providers are registered. Check the backend logs for details about why providers failed to load."
        />
      ) : null}

      <div className="space-y-3">
        {sortedProviders.map((instructions) => (
          <ProviderCard
            key={instructions.provider}
            instructions={instructions}
            accounts={accountsByProvider[instructions.provider] ?? []}
            onConnect={() => setConnectProvider(instructions.provider)}
            onDisconnect={() => {
              /* Disconnect happens per-account in AccountList. */
            }}
          />
        ))}
      </div>

      {featureEnabled && sortedProviders.length > 0 ? (
        <Card className="text-xs text-fg-muted space-y-1">
          <div className="flex items-center gap-1">
            <Plug size={12} />
            <span className="font-medium">What the agent can do</span>
          </div>
          <ul className="list-disc pl-5 space-y-0.5">
            <li>Search connected mailboxes and Drive by keyword, sender, date, or attachment presence.</li>
            <li>Read messages, list attachments, and retrieve approved attachments locally.</li>
            <li>Read calendar events in a requested time range.</li>
            <li>Return the original URL for any item without opening it.</li>
          </ul>
          <p>
            The agent never sees OAuth tokens or raw provider responses. All
            access is through the registered integration tools, which call
            the same endpoints your browser calls.
          </p>
        </Card>
      ) : null}

      <ConnectFlow
        open={connectProvider !== null}
        provider={connectProvider}
        providerDisplayName={connectProviderInfo?.display_name ?? "provider"}
        onClose={() => setConnectProvider(null)}
        onConnected={() => {
          accountsQuery.refetch();
        }}
      />

      {accountsQuery.data?.items && accountsQuery.data.items.length > 0 ? (
        <div className="text-xs text-fg-muted flex items-center gap-2">
          <Badge tone="info">
            {accountsQuery.data.items.filter((a) => a.status === "connected").length}
          </Badge>
          <span>
            connected account
            {accountsQuery.data.items.filter((a) => a.status === "connected").length === 1 ? "" : "s"}
          </span>
        </div>
      ) : null}
    </div>
  );
}