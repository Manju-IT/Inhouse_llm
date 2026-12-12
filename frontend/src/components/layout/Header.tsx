import { Moon, Sun, SunMoon } from "lucide-react";
import { StatusIndicator } from "../StatusIndicator";
import { useThemeStore } from "../../store/theme";

export function Header() {
  const mode = useThemeStore((s) => s.mode);
  const setMode = useThemeStore((s) => s.setMode);

  const cycle = () => {
    if (mode === "system") setMode("light");
    else if (mode === "light") setMode("dark");
    else setMode("system");
  };

  const Icon = mode === "light" ? Sun : mode === "dark" ? Moon : SunMoon;

  return (
    <header className="h-14 border-b border-border px-6 flex items-center justify-between bg-surface">
      <div className="text-sm text-fg-muted">Local mode · no cloud services</div>
      <div className="flex items-center gap-4">
        <StatusIndicator />
        <button
          onClick={cycle}
          className="p-2 rounded hover:bg-surface-muted text-fg-muted hover:text-fg"
          aria-label={`Theme: ${mode}`}
          title={`Theme: ${mode}`}
        >
          <Icon size={16} />
        </button>
      </div>
    </header>
  );
}