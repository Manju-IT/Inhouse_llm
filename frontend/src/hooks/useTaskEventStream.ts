import { useEffect, useState } from "react";
import { apiClient, ApiError } from "../api/client";
import type { TaskEvent, TaskEventKind } from "../api/types";
const TERMINAL_KINDS = new Set<TaskEventKind>([
  "task.completed", "task.failed", "task.cancelled", "task.partially_completed",
]);
export interface TaskEventStreamState {
  events: TaskEvent[];
  isConnected: boolean;
  error: { code: string; message: string } | null;
  isTerminal: boolean;
}

/** Cursor-based durable polling. No permanently occupied HTTP/1.1 socket.
 * Reconnect automatically and distinguish event transport from task state.
 */
export function useTaskEventStream(publicId: string | null): TaskEventStreamState {
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<{code: string; message: string} | null>(null);
  const [isTerminal, setIsTerminal] = useState(false);
  useEffect(() => {
    setEvents([]); setIsConnected(false); setError(null); setIsTerminal(false);
    if (!publicId) return;
    let stopped = false, seq = 0, timer: ReturnType<typeof setTimeout>;
    let failures = 0;
    const poll = async () => {
      try {
        const result = await apiClient.listTaskEvents(publicId, seq);
        if (stopped) return;
        failures = 0;
        setIsConnected(true); setError(null);
        const fresh = result.items.filter(e => e.seq > seq);
        if (fresh.length) {
          seq = Math.max(...fresh.map(e => e.seq));
          setEvents(prev => [...prev, ...fresh]);
          if (fresh.some(e => TERMINAL_KINDS.has(e.kind))) {
            setIsTerminal(true); return;
          }
        }
        // A terminal task can survive a crash before a final event is delivered.
        if (fresh.length === 0) {
          const task = await apiClient.getTask(publicId);
          if (stopped) return;
          if (["completed","failed","cancelled","interrupted","partially_completed"].includes(task.status)) {
            setIsTerminal(true); return;
          }
        }
      } catch (err) {
        if (stopped) return;
        failures++;
        setIsConnected(false);
        setError({code: err instanceof ApiError ? err.code : "event_poll_error",
          message: "Event updates interrupted; reconnecting automatically. " + (err instanceof Error ? err.message : "")});
      }
      if (!stopped) timer = setTimeout(poll, Math.min(10000, 1200 * 2 ** Math.min(failures, 3)));
    };
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [publicId]);
  return { events, isConnected, error, isTerminal };
}
