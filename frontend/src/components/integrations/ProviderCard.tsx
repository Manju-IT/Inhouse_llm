import { CheckCircle2, AlertTriangle, Plug, ShieldAlert } from "lucide-react";
import type {
  ConnectionInstructions,
  IntegrationAccount,
} from "../../api/types";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { Card } from "../primitives/Card";
import { AccountList } from "./AccountList";

const CATEGORY_LABEL: Record<string, string> = {
  email: "Email",
  drive: "Cloud files",
  calendar: "Calendar",
};

const CAPABILITY_LABEL: Record<string, string> = {
  email_search: "search",
  email_read: "read",
  email_attachments: "attachments",
  email_open: "open in browser",
  drive_search: "search",
  drive_read: "read",
  drive_download: "download",
  calendar_read: "read events",
  calendar_details: "event details",
};

interface Props {
  instructions: ConnectionInstructions;
  accounts: IntegrationAccount[];
  onConnect: () => void;
  onDisconnect: () => void;
}

function providerStatusTone(instructions: ConnectionInstructions): BadgeTone {
  if (!instructions.available_now) return "danger";
  if (instructions.requires_authorization) return "warning";
  return "success";
}

function providerStatusLabel(instructions: ConnectionInstructions): string {
  if (!instructions.available_now) {
    return instructions.requires_configuration
      ? "not configured"
      : "unavailable";
  }
  return "ready";
}

export function ProviderCard({
  instructions,
  accounts,
  onConnect,
  onDisconnect,
}: Props) {
  const hasAccounts = accounts.length > 0;
  const canConnect = instructions.available_now;

  return (
    <Card className="space-y-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <Plug size={16} className="text-accent" />
            <h2 className="text-base font-semibold">
              {instructions.display_name}
            </h2>
            <Badge tone="neutral">
              {CATEGORY_LABEL[instructions.category] ?? instructions.category}
            </Badge>
            <Badge tone={providerStatusTone(instructions)}>
              {providerStatusLabel(instructions)}
            </Badge>
          </div>
          <div className="flex flex-wrap gap-1 mt-2">
            {instructions.capabilities.map((cap) => (
              <Badge key={cap} tone="info">
                {CAPABILITY_LABEL[cap] ?? cap}
              </Badge>
            ))}
          </div>
          <div className="flex flex-wrap gap-1 mt-1 text-xs text-fg-muted">
            <span>auth:</span>
            {instructions.supported_auth_kinds.map((kind) => (
              <span key={kind} className="font-mono">
                {kind}
              </span>
            ))}
          </div>
        </div>
        <div className="shrink-0">
          {canConnect ? (
            <Button
              variant={hasAccounts ? "secondary" : "primary"}
              size="sm"
              onClick={onConnect}
            >
              {hasAccounts ? "Add account" : "Connect"}
            </Button>
          ) : null}
        </div>
      </div>

      {instructions.requires_configuration && instructions.configuration_hint ? (
        <div className="flex items-start gap-2 text-xs bg-warning/10 border border-warning/30 rounded p-2">
          <AlertTriangle size={14} className="text-warning shrink-0 mt-0.5" />
          <div>
            <div className="font-medium text-warning">Configuration required</div>
            <p className="text-fg-muted whitespace-pre-line mt-0.5">
              {instructions.configuration_hint}
            </p>
          </div>
        </div>
      ) : null}

      {!instructions.requires_configuration
        && instructions.requires_authorization
        && !hasAccounts ? (
        <div className="flex items-start gap-2 text-xs bg-surface-muted border border-border rounded p-2">
          <ShieldAlert size={14} className="text-fg-muted shrink-0 mt-0.5" />
          <div>
            <div className="font-medium">Not connected</div>
            <p className="text-fg-muted mt-0.5">
              {instructions.authorization_hint ??
                "Click Connect to authorize this provider."}
            </p>
          </div>
        </div>
      ) : null}

      {hasAccounts ? (
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <CheckCircle2 size={14} className="text-success" />
            <span className="text-xs font-medium">
              Connected account{accounts.length === 1 ? "" : "s"}
            </span>
          </div>
          <AccountList accounts={accounts} />
          <div className="text-[11px] text-fg-muted">
            Removing an account deletes its tokens from Windows Credential
            Manager. The account is retained in the audit log.
          </div>
        </div>
      ) : null}
    </Card>
  );
}