import { useEffect, useState } from "react";
import {
  useBrowseDirectory,
  useCreateSearchRoot,
  useDrives,
  useUserFolders,
} from "../../api/queries";
import type { DirectoryListing } from "../../api/types";
import { Button } from "../primitives/Button";
import { Dialog } from "../primitives/Dialog";
import { Input } from "../primitives/Input";
import { Spinner } from "../primitives/Spinner";
import { notify } from "../../lib/notify";

interface Props {
  open: boolean;
  onClose: () => void;
}

export function AddSearchRootDialog({ open, onClose }: Props) {
  const drivesQuery = useDrives();
  const userFoldersQuery = useUserFolders();
  const browse = useBrowseDirectory();
  const create = useCreateSearchRoot();

  const [path, setPath] = useState("");
  const [label, setLabel] = useState("");
  const [listing, setListing] = useState<DirectoryListing | null>(null);

  useEffect(() => {
    if (open) {
      setPath("");
      setLabel("");
      setListing(null);
    }
  }, [open]);

  const goTo = async (target: string) => {
    try {
      const data = await browse.mutateAsync({ path: target });
      setPath(data.path);
      setListing(data);
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Cannot browse path.");
    }
  };

  const submit = async () => {
    if (!path.trim()) {
      notify.error("Choose a folder first.");
      return;
    }
    try {
      await create.mutateAsync({
        path: path.trim(),
        label: label.trim() || null,
      });
      notify.success("Search root added.");
      onClose();
    } catch (err) {
      notify.error(err instanceof Error ? err.message : "Failed to add root.");
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Add search root"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={submit} loading={create.isPending}>
            Add root
          </Button>
        </>
      }
    >
      <div className="space-y-3 text-sm">
        <div>
          <label className="block mb-1 font-medium">Quick picks</label>
          <div className="flex flex-wrap gap-1">
            {userFoldersQuery.data?.filter((f) => f.exists).map((f) => (
              <Button
                key={f.kind}
                size="sm"
                variant="secondary"
                onClick={() => goTo(f.path)}
              >
                {f.kind}
              </Button>
            ))}
            {drivesQuery.data?.map((d) => (
              <Button
                key={d.path}
                size="sm"
                variant="secondary"
                onClick={() => goTo(d.path)}
              >
                {d.label || d.path}
              </Button>
            ))}
          </div>
        </div>

        <div>
          <label className="block mb-1 font-medium">Path</label>
          <Input
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="Absolute path under an approved root"
          />
        </div>

        <div>
          <label className="block mb-1 font-medium">Label (optional)</label>
          <Input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="e.g. Work projects"
          />
        </div>

        {browse.isPending ? <Spinner label="Loading folder…" /> : null}
        {listing ? (
          <div className="border border-border rounded max-h-48 overflow-auto">
            {listing.entries.filter((e) => e.is_directory).map((entry) => (
              <button
                key={entry.path}
                onClick={() => goTo(entry.path)}
                className="block w-full text-left px-2 py-1 text-xs hover:bg-surface-muted"
              >
                📁 {entry.name}
              </button>
            ))}
            {listing.entries.filter((e) => e.is_directory).length === 0 ? (
              <p className="text-xs text-fg-muted p-2">No subdirectories.</p>
            ) : null}
          </div>
        ) : null}
        {browse.isError ? (
          <p className="text-xs text-danger">
            {browse.error instanceof Error
              ? browse.error.message
              : "Cannot browse this path."}
          </p>
        ) : null}
      </div>
    </Dialog>
  );
}