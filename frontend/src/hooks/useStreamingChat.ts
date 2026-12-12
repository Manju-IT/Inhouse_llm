import { useCallback, useEffect, useRef, useState } from "react";
import { apiClient, ApiError } from "../api/client";
import type { ChatRequest, ChatUsage, StreamEvent } from "../api/types";

export interface StreamingChatState {
  isStreaming: boolean;
  requestId: string | null;
  error: { code: string; message: string } | null;
}

export interface StreamingChatCallbacks {
  onDelta: (text: string) => void;
  onDone: (usage: ChatUsage | null, finishReason: string | null) => void;
  onError: (code: string, message: string) => void;
}

function newRequestId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID().replace(/-/g, "");
  }
  return Math.random().toString(36).slice(2) + Date.now().toString(36);
}

export function useStreamingChat() {
  const [state, setState] = useState<StreamingChatState>({
    isStreaming: false,
    requestId: null,
    error: null,
  });
  const abortRef = useRef<AbortController | null>(null);
  const activeRequestIdRef = useRef<string | null>(null);

  // Clean up on unmount.
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      const rid = activeRequestIdRef.current;
      if (rid) {
        // Fire-and-forget; the backend may have already finished.
        apiClient.cancelInference(rid).catch(() => undefined);
      }
    };
  }, []);

  const start = useCallback(
    async (payload: ChatRequest, callbacks: StreamingChatCallbacks) => {
      const requestId = payload.request_id ?? newRequestId();
      activeRequestIdRef.current = requestId;
      const controller = new AbortController();
      abortRef.current = controller;
      setState({ isStreaming: true, requestId, error: null });

      const onEvent = (event: StreamEvent) => {
        if (event.kind === "delta" && event.text_delta) {
          callbacks.onDelta(event.text_delta);
          return;
        }
        if (event.kind === "done") {
          callbacks.onDone(event.usage, event.finish_reason);
          return;
        }
        if (event.kind === "error") {
          callbacks.onError(
            event.error_code ?? "stream_error",
            event.error_message ?? "The stream failed.",
          );
        }
        // ``start``, ``thinking``, ``tool_call`` are not surfaced in
        // Phase 2 UI. They are valid no-ops here. Phase 3 will use
        // ``tool_call`` for the execution timeline.
      };

      try {
        await apiClient.streamChat(
          { ...payload, request_id: requestId },
          { onEvent, signal: controller.signal },
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (err instanceof ApiError) {
          callbacks.onError(err.code, err.message);
        } else {
          callbacks.onError(
            "stream_error",
            err instanceof Error ? err.message : "Unexpected streaming error.",
          );
        }
      } finally {
        activeRequestIdRef.current = null;
        abortRef.current = null;
        setState((prev) => ({ ...prev, isStreaming: false, requestId: null }));
      }
    },
    [],
  );

  const cancel = useCallback(async () => {
    const rid = activeRequestIdRef.current;
    // Abort the local reader so the UI stops immediately.
    abortRef.current?.abort();
    if (rid) {
      try {
        await apiClient.cancelInference(rid);
      } catch {
        // Best-effort: the backend's own cancel registry is authoritative.
      }
    }
  }, []);

  return { ...state, start, cancel };
}