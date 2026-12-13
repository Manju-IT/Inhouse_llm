import { useEffect, useRef, useState } from "react";
import { ExternalLink } from "lucide-react";
import type { IntegrationProviderName } from "../../api/types";
import { useIntegrationOAuthStart, useIntegrationAccounts } from "../../api/queries";
import { Button } from "../primitives/Button";
import { Dialog } from "../primitives/Dialog";
import { notify } from "../../lib/notify";

interface Props {
  open: boolean;
  provider: IntegrationProviderName | null;
  providerDisplayName: string;
  onClose: () => void;
  onConnected: () => void;
}

const POLL_INTERVAL_MS = 1_500;
const POLL_TIMEOUT_MS = 180_000; // 3 minutes — plenty of time to log in

export function ConnectFlow({
  open,
  provider,
  providerDisplayName,
  onClose,
  onConnected,
}: Props) {
  const oauthStart = useIntegrationOAuthStart();
  const accountsQuery = useIntegrationAccounts();

  const [started, setStarted] = useState(false);
  const [authorizationUrl, setAuthorizationUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const initialCountRef = useRef<number | null>(null);
  const pollDeadlineRef = useRef<number | null>(null);
  const intervalRef = useRef<number | null>(null);

  useEffect(() => {
    if (!open) {
      // Reset state on close.
      setStarted(false);
      setAuthorizationUrl(null);
      setError(null);
      initialCountRef.current = null;
      pollDeadlineRef.current = null;
      if (intervalRef.current !== null) {
        window.clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
      return;
    }

    if (!provider || started) return;

    // Record how many accounts existed before the flow, so we can detect
    // the *new* account rather than counting pre-existing ones.
    const existing = accountsQuery.data?.items.filter(
      (a) => a.provider === provider && a.status === "connected",
    ).length ?? 0;
    initialCountRef.current = existing;

    const begin = async () => {
      try {
        const response = await oauthStart.mutateAsync(provider);
        setAuthorizationUrl(response.authorization_url);
        setStarted(true);
        // Open the authorization URL in a new window. Browsers may block
        // popups triggered by a state change; users clicking "Connect"
        // first satisfies the interaction requirement.
        window.open(response.authorization_url, "_blank", "noopener,noreferrer");
        // Start polling for the new account.
        pollDeadlineRef.current = Date.now() + POLL_TIMEOUT_MS;
        intervalRef.current = window.setInterval(() => {
          if (Date.now() > (pollDeadlineRef.current ?? 0)) {
            if (intervalRef.current !== null) {
              window.clearInterval(intervalRef.current);
              intervalRef.current = null;
            }
            setError(
              "Authorization took too long. If you completed the consent flow, refresh the page; otherwise try again.",
            );
            return;
          }
          accountsQuery.refetch().then((result) => {
            const current = result.data?.items.filter(
              (a) => a.provider === provider && a.status === "connected",
            ).length ?? 0;
            if (current > (initialCountRef.current ?? 0)) {
              if (intervalRef.current !== null) {
                window.clearInterval(intervalRef.current);
                intervalRef.current = null;
              }
              notify.success(`${providerDisplayName} connected.`);
              onConnected();
              onClose();
            }
          });
        }, POLL_INTERVAL_MS);
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to start authorization.",
        );
      }
    };

    void begin();

    return () => {
      if (intervalRef.current !== null) {
        window.clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, provider, started]);

  if (!provider) return null;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`Connect ${providerDisplayName}`}
      footer={
        <>
          {authorizationUrl ? (
            <Button
              variant="secondary"
              onClick={() =>
                window.open(authorizationUrl, "_blank", "noopener,noreferrer")
              }
            >
              <ExternalLink size={12} /> Reopen sign-in window
            </Button>
          ) : null}
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-sm">
        {error ? (
          <div className="border border-danger/40 bg-danger/10 rounded p-2">
            <p className="text-danger text-xs">{error}</p>
          </div>
        ) : null}

        {oauthStart.isPending && !started ? (
          <p className="text-fg-muted">Starting authorization…</p>
        ) : null}

        {started ? (
          <div className="space-y-2">
            <p>
              A new browser window has opened with {providerDisplayName}'s
              sign-in page.
            </p>
            <ol className="text-xs text-fg-muted list-decimal pl-5 space-y-1">
              <li>Sign in to the account you want PersonalOS to access.</li>
              <li>Review and approve the requested read-only permissions.</li>
              <li>
                You will see a "Connected" page — you can close that
                browser window.
              </li>
              <li>This dialog will close automatically when the account is detected.</li>
            </ol>
            <p className="text-xs text-fg-muted">
              If the sign-in window did not open, use the "Reopen sign-in
              window" button below.
            </p>
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}