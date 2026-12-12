import { useEffect, useRef, useState } from "react";
import { apiClient, ApiError } from "../api/client";
import type { TaskEvent, TaskEventKind } from "../api/types";

const TERMINAL_KINDS = new Set<TaskEventKind>([
  "task.completed",
  "task.failed",
  "task.cancelled",
  "task.partially_completed",
]);

export interface TaskEventStreamState {
  events: TaskEvent[];
  isConnected: boolean;
  error: { code: string; message: string } | null;
  isTerminal: boolean;
}

/**
 * Stream the full event history for one task.
 *
 * Always requests ``since=0`` so a fresh page mount sees the whole
 * timeline. The backend replays persisted events and then hands off to
 * the live SSE queue; the stream closes automatically after a terminal
 * event. Re-mounting (page refresh) replays again — cheap because the
 * backend returns as soon as the terminal event is reached.
 */
export function useTaskEventStream(publicId: string | null): TaskEventStreamState {
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);
  const [isTerminal, setIsTerminal] = useState(false);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!publicId) {
      setEvents([]);
      setIsConnected(false);
      setError(null);
      setIsTerminal(false);
      return;
    }

    setEvents([]);
    setIsConnected(false);
    setError(null);
    setIsTerminal(false);

    const controller = new AbortController();
    controllerRef.current = controller;
    let cancelled = false;

    (async () => {
      setIsConnected(true);
      try {
        await apiClient.streamTaskEvents(publicId, 0, {
          signal: controller.signal,
          onEvent: (event) => {
            if (cancelled) return;
            setEvents((prev) => [...prev, event]);
            if (TERMINAL_KINDS.has(event.kind)) {
              setIsTerminal(true);
            }
          },
        });
      } catch (err) {
        if (cancelled) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
        if (err instanceof ApiError) {
          setError({ code: err.code, message: err.message });
        } else {
          setError({
            code: "stream_error",
            message: err instanceof Error ? err.message : "The event stream failed.",
          });
        }
      } finally {
        if (!cancelled) setIsConnected(false);
      }
    })();

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [publicId]);

  return { events, isConnected, error, isTerminal };
}