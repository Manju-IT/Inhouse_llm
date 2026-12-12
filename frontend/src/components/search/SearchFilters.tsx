import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { DocumentKind, FileKind, SearchMode } from "../../api/types";
import { Input } from "../primitives/Input";
import { Select } from "../primitives/Select";

export interface FiltersState {
  mode: SearchMode;
  fileKinds: FileKind[];
  documentKinds: DocumentKind[];
  extensions: string;
  modifiedAfter: string;
  modifiedBefore: string;
  minSizeBytes: string;
  maxSizeBytes: string;
  enableSemantic: boolean;
  snippets: boolean;
}

export const DEFAULT_FILTERS: FiltersState = {
  mode: "mixed",
  fileKinds: [],
  documentKinds: [],
  extensions: "",
  modifiedAfter: "",
  modifiedBefore: "",
  minSizeBytes: "",
  maxSizeBytes: "",
  enableSemantic: false,
  snippets: true,
};

const FILE_KINDS: FileKind[] = [
  "document", "source_code", "image", "audio", "video",
  "archive", "binary", "other",
];

const DOCUMENT_KINDS: DocumentKind[] = [
  "pdf", "docx", "xlsx", "pptx", "txt", "markdown", "csv",
  "json", "xml", "html", "source_code", "archive",
];

interface Props {
  value: FiltersState;
  onChange: (next: FiltersState) => void;
  semanticEnabled: boolean;
}

export function SearchFilters({ value, onChange, semanticEnabled }: Props) {
  const [open, setOpen] = useState(true);

  const toggleFileKind = (kind: FileKind) => {
    const set = new Set(value.fileKinds);
    if (set.has(kind)) set.delete(kind); else set.add(kind);
    onChange({ ...value, fileKinds: Array.from(set) });
  };

  const toggleDocKind = (kind: DocumentKind) => {
    const set = new Set(value.documentKinds);
    if (set.has(kind)) set.delete(kind); else set.add(kind);
    onChange({ ...value, documentKinds: Array.from(set) });
  };

  return (
    <div className="border border-border rounded-lg bg-surface-muted/40">
      <button
        onClick={() => setOpen(!open)}
        className="w-full flex items-center justify-between px-3 py-2 text-sm font-medium"
      >
        <span>Filters</span>
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      </button>
      {open ? (
        <div className="px-3 pb-3 space-y-3 text-xs">
          <div>
            <label className="block mb-1 font-medium">Mode</label>
            <Select
              value={value.mode}
              onChange={(e) =>
                onChange({ ...value, mode: e.target.value as SearchMode })
              }
            >
              <option value="mixed">Mixed (filename + content)</option>
              <option value="filename">Filename only</option>
              <option value="content">Content only</option>
            </Select>
          </div>

          <div>
            <div className="font-medium mb-1">File types</div>
            <div className="flex flex-wrap gap-1">
              {FILE_KINDS.map((kind) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => toggleFileKind(kind)}
                  className={`px-2 py-0.5 rounded border ${
                    value.fileKinds.includes(kind)
                      ? "bg-accent text-accent-fg border-accent"
                      : "border-border bg-surface text-fg-muted hover:bg-surface-muted"
                  }`}
                >
                  {kind}
                </button>
              ))}
            </div>
          </div>

          <div>
            <div className="font-medium mb-1">Document formats</div>
            <div className="flex flex-wrap gap-1">
              {DOCUMENT_KINDS.map((kind) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => toggleDocKind(kind)}
                  className={`px-2 py-0.5 rounded border ${
                    value.documentKinds.includes(kind)
                      ? "bg-accent text-accent-fg border-accent"
                      : "border-border bg-surface text-fg-muted hover:bg-surface-muted"
                  }`}
                >
                  {kind}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="block mb-1 font-medium">Extensions</label>
            <Input
              value={value.extensions}
              onChange={(e) => onChange({ ...value, extensions: e.target.value })}
              placeholder=".pdf, .py, .md"
            />
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block mb-1 font-medium">Modified after</label>
              <Input
                type="date"
                value={value.modifiedAfter}
                onChange={(e) => onChange({ ...value, modifiedAfter: e.target.value })}
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">Modified before</label>
              <Input
                type="date"
                value={value.modifiedBefore}
                onChange={(e) => onChange({ ...value, modifiedBefore: e.target.value })}
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">Min size (bytes)</label>
              <Input
                type="number"
                value={value.minSizeBytes}
                onChange={(e) => onChange({ ...value, minSizeBytes: e.target.value })}
                placeholder="0"
              />
            </div>
            <div>
              <label className="block mb-1 font-medium">Max size (bytes)</label>
              <Input
                type="number"
                value={value.maxSizeBytes}
                onChange={(e) => onChange({ ...value, maxSizeBytes: e.target.value })}
                placeholder="∞"
              />
            </div>
          </div>

          <div className="space-y-1">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={value.snippets}
                onChange={(e) => onChange({ ...value, snippets: e.target.checked })}
              />
              <span>Show matched snippets</span>
            </label>
            <label
              className={`flex items-center gap-2 ${
                semanticEnabled ? "" : "opacity-50"
              }`}
            >
              <input
                type="checkbox"
                disabled={!semanticEnabled}
                checked={value.enableSemantic && semanticEnabled}
                onChange={(e) =>
                  onChange({ ...value, enableSemantic: e.target.checked })
                }
              />
              <span>
                Use semantic search
                {!semanticEnabled ? (
                  <span className="text-fg-muted"> (disabled in Settings)</span>
                ) : null}
              </span>
            </label>
          </div>
        </div>
      ) : null}
    </div>
  );
}