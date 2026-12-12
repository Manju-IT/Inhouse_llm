import { useEffect } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { ErrorBoundary } from "./components/ErrorBoundary";
import { Notifications } from "./components/Notifications";
import { AppLayout } from "./components/layout/AppLayout";
import { useThemeStore } from "./store/theme";

import AssistantPage from "./pages/AssistantPage";
import SearchPage from "./pages/SearchPage";
import TasksPage from "./pages/TasksPage";
import ComputerPage from "./pages/ComputerPage";
import BrowserPage from "./pages/BrowserPage";
import IntegrationsPage from "./pages/IntegrationsPage";
import ModelsPage from "./pages/ModelsPage";
import KnowledgePage from "./pages/KnowledgePage";
import PermissionsPage from "./pages/PermissionsPage";
import AuditPage from "./pages/AuditPage";
import SettingsPage from "./pages/SettingsPage";
import NotFoundPage from "./pages/NotFoundPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 30_000,
    },
  },
});

export default function App() {
  const applyTheme = useThemeStore((s) => s.apply);

  useEffect(() => {
    applyTheme();
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => {
      if (useThemeStore.getState().mode === "system") {
        applyTheme();
      }
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [applyTheme]);

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <Routes>
            <Route element={<AppLayout />}>
              <Route path="/" element={<Navigate to="/assistant" replace />} />
              <Route path="/assistant" element={<AssistantPage />} />
              <Route path="/search" element={<SearchPage />} />
              <Route path="/tasks" element={<TasksPage />} />
              <Route path="/computer" element={<ComputerPage />} />
              <Route path="/browser" element={<BrowserPage />} />
              <Route path="/integrations" element={<IntegrationsPage />} />
              <Route path="/models" element={<ModelsPage />} />
              <Route path="/knowledge" element={<KnowledgePage />} />
              <Route path="/permissions" element={<PermissionsPage />} />
              <Route path="/audit" element={<AuditPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
        <Notifications />
      </QueryClientProvider>
    </ErrorBoundary>
  );
}