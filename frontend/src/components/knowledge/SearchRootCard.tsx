import { Folder, FolderX, Pause, Play, Trash2 } from "lucide-react";
import type { SearchRoot } from "../../api/types";
import { Badge } from "../primitives/Badge";
import { Button } from "../primitives/Button";
import { Card } from "../primitives/Card";

interface Props {
  root: SearchRoot;
  onToggleEnabled: () => void;
  onDelete: () => void;
  isToggling?: boolean;
  isDeleting?: boolean;
}

export function SearchRootCard({
  root, onToggleEnabled, onDelete, isToggling, isDeleting,
}: Props) {
  return (
    <Card className="space-y-2">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex items-center gap-2">
          <Folder size={16} className="text-fg-muted shrink-0" />
          <div className="min-w-0">
            <div className="text-sm font-medium truncate">
              {root.label || root.path}
            </div>
            <div className="text-xs text-fg-muted font-mono break-all">
              {root.path}
            </div>
          </div>
        </div>
        <div className="flex gap-1 shrink-0">
          <Button
            size="sm"
            variant="ghost"
            onClick={onToggleEnabled}
            loading={isToggling}
            title={root.enabled ? "Disable root" : "Enable root"}
          >
            {root.enabled ? <Pause size={12} /> : <Play size={12} />}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={onDelete}
            loading={isDeleting}
            title="Remove search root"
          >
            <Trash2 size={12} />
          </Button>
        </div>
      </div>
      <div className="flex flex-wrap gap-1">
        <Badge tone={root.enabled ? "success" : "neutral"}>
          {root.enabled ? "enabled" : "disabled"}
        </Badge>
        {root.recursive ? <Badge tone="info">recursive</Badge> : null}
        {root.follow_symlinks ? (
          <Badge tone="warning">follows symlinks</Badge>
        ) : null}
        {root.include_hidden ? <Badge tone="warning">includes hidden</Badge> : null}
        {root.exclude_directories && root.exclude_directories.length > 0 ? (
          <Badge tone="neutral">
            excludes {root.exclude_directories.length} dirs
          </Badge>
        ) : null}
      </div>
      {root.notes ? (
        <p className="text-xs text-fg-muted">{root.notes}</p>
      ) : null}
    </Card>
  );
}