import type { ModelMetadata } from "../../api/types";
import { Badge, type BadgeTone } from "../primitives/Badge";
import { Select } from "../primitives/Select";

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

interface Props {
  models: ModelMetadata[];
  selected: string | null;
  onSelect: (name: string) => void;
  disabled?: boolean;
}

export function ModelPicker({
  models,
  selected,
  onSelect,
  disabled = false,
}: Props) {
  if (models.length === 0) {
    return (
      <div className="text-xs text-fg-muted">
        No models installed in Ollama.
      </div>
    );
  }

  const current = models.find((m) => m.name === selected) ?? null;

  return (
    <div className="flex flex-col gap-1 min-w-0">
      <Select
        value={selected ?? ""}
        onChange={(e) => onSelect(e.target.value)}
        disabled={disabled}
        className="text-xs"
      >
        {models.map((m) => (
          <option key={m.name} value={m.name}>
            {m.name}
            {m.parameter_size ? ` · ${m.parameter_size}` : ""}
          </option>
        ))}
      </Select>
      {current ? (
        <div className="flex gap-1 flex-wrap">
          <Badge tone={capTone(current.capabilities.text_generation)}>
            {capLabel("text", current.capabilities.text_generation)}
          </Badge>
          <Badge tone={capTone(current.capabilities.tool_calling)}>
            {capLabel("tools", current.capabilities.tool_calling)}
          </Badge>
          <Badge tone={capTone(current.capabilities.vision)}>
            {capLabel("vision", current.capabilities.vision)}
          </Badge>
          <Badge tone={capTone(current.capabilities.structured_output)}>
            {capLabel("json", current.capabilities.structured_output)}
          </Badge>
        </div>
      ) : null}
    </div>
  );
}