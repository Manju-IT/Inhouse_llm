import { create } from "zustand";

export type NotificationKind = "info" | "success" | "warning" | "error";

export interface Notification {
  id: string;
  kind: NotificationKind;
  message: string;
}

interface NotificationState {
  items: Notification[];
  push: (kind: NotificationKind, message: string, ttlMs?: number) => void;
  remove: (id: string) => void;
}

function makeId(): string {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}

export const useNotificationStore = create<NotificationState>((set, get) => ({
  items: [],
  push: (kind, message, ttlMs = 5000) => {
    const id = makeId();
    set({ items: [...get().items, { id, kind, message }] });
    if (ttlMs > 0) {
      setTimeout(() => get().remove(id), ttlMs);
    }
  },
  remove: (id) =>
    set({ items: get().items.filter((n) => n.id !== id) }),
}));

export const notify = {
  info: (msg: string) => useNotificationStore.getState().push("info", msg),
  success: (msg: string) => useNotificationStore.getState().push("success", msg),
  warning: (msg: string) => useNotificationStore.getState().push("warning", msg),
  error: (msg: string) => useNotificationStore.getState().push("error", msg),
};