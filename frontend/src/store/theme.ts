import { create } from "zustand";
import { persist } from "zustand/middleware";

export type ThemeMode = "light" | "dark" | "system";

interface ThemeState {
  mode: ThemeMode;
  setMode: (mode: ThemeMode) => void;
  apply: () => void;
}

function resolveMode(mode: ThemeMode): "light" | "dark" {
  if (mode === "system") {
    return window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }
  return mode;
}

export const useThemeStore = create<ThemeState>()(
  persist(
    (set, get) => ({
      mode: "system",
      setMode: (mode) => {
        set({ mode });
        get().apply();
      },
      apply: () => {
        const effective = resolveMode(get().mode);
        document.documentElement.classList.toggle(
          "dark",
          effective === "dark",
        );
      },
    }),
    { name: "personalos-theme" },
  ),
);