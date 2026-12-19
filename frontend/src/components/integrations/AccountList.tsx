import { LogOut, RefreshCw, UserCircle2 } from "lucide-react";
import type { IntegrationAccount } from "../../api/types";
import {
  useDisconnectIntegrationAccount,
  useRefreshIntegrationAccount,
} from "../../api/queries";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { notify } from "../../lib/notify";

function statusTone(status: IntegrationAccount["status"]): BadgeTone {
  switch (status) {
    case "connected": return "success";
    case "needs_reauth": return "warning";
    case "error": return "danger";
    default: return "neutral";
  }
}

function statusLabel(status: IntegrationAccount["status"]): string {
  switch (status) {
    case "connected": return "connected";
    case "needs_reauth": return "reconnect needed";
    case "error": return "error";
    case "disconnected": return "disconnected";
    default: return status;
  }
}

interface Props {
  accounts: IntegrationAccount[];
}

export function AccountList({ accounts }: Props) {
  const disconnect = useDisconnectIntegrationAccount();
  const refresh = useRefreshIntegrationAccount();

  if (accounts.length === 0) {
    return null;
  }

  const handleDisconnect = async (account: IntegrationAccount) => {
    const label = account.email || account.display_name || account.account_key;
    if (!window.confirm(`Disconnect ${label}? Tokens will be removed from Windows Credential Manager.`)) {
      return;
    }
    try {
      await disconnect.mutateAsync(account.id);
      notify.success(`Disconnected ${label}.`);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Disconnect failed.");
    }
  };

  const handleRefresh = async (account: IntegrationAccount) => {
    try {
      await refresh.mutateAsync(account.id);
      notify.success("Token refreshed.");
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Refresh failed.");
    }
  };

  return (
    <div className="space-y-2">
      {accounts.map((account) => (
        <div
          key={account.id}
          className="flex items-center gap-3 border border-border rounded p-2 bg-surface"
        >
          {account.avatar_url ? (
            <img
              src={account.avatar_url}
              alt=""
              className="w-8 h-8 rounded-full object-cover shrink-0"
              onError={(e) => { (e.currentTarget as HTMLImageElement).style.display = "none"; }}
            />
          ) : (
            <UserCircle2 size={32} className="text-fg-muted shrink-0" />
          )}
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-sm font-medium truncate">
                {account.display_name || account.email || account.account_key} <span className="text-xs text-fg-muted">· Account {account.id}</span>
              </span>
              <Badge tone={statusTone(account.status)}>
                {statusLabel(account.status)}
              </Badge>
              <Badge tone="neutral">{account.auth_kind}</Badge>
            </div>
            {account.email ? (
              <div className="text-xs text-fg-muted font-mono truncate">
                {account.email}
              </div>
            ) : null}
            {account.token_expires_at ? (
              <div className="text-[11px] text-fg-muted">
                Token expires {new Date(account.token_expires_at).toLocaleString()}
              </div>
            ) : null}
            {account.last_error ? (
              <div className="text-[11px] text-warning truncate">
                {account.last_error}
              </div>
            ) : null}
          </div>
          <div className="flex gap-1 shrink-0">
            <Button
              size="sm"
              variant="ghost"
              onClick={() => handleRefresh(account)}
              loading={refresh.isPending && refresh.variables === account.id}
              title="Refresh token"
            >
              <RefreshCw size={12} />
            </Button>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => handleDisconnect(account)}
              loading={disconnect.isPending && disconnect.variables === account.id}
              title="Disconnect"
            >
              <LogOut size={12} />
            </Button>
          </div>
        </div>
      ))}
    </div>
  );
}