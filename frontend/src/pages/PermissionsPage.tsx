import { UnavailableState } from "../components/primitives/UnavailableState";

export default function PermissionsPage() {
  return (
    <div className="max-w-3xl mx-auto space-y-4">
      <header>
        <h1 className="text-xl font-semibold">Permissions</h1>
        <p className="text-sm text-fg-muted">
          Per-scope decisions and pending approval requests.
        </p>
      </header>
      <UnavailableState
        title="Approval queue"
        phase="Interactive approvals become useful once tool execution lands (Phase 3 onward)"
        body="Permission policies exist in the database and are enforced by the backend's security layer today. The interactive approval UI will be built alongside the tools that produce approval requests."
      />
    </div>
  );
}