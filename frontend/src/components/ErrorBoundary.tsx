import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    // eslint-disable-next-line no-console
    console.error("UI error", error, info);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="min-h-screen flex items-center justify-center p-8 bg-surface text-fg">
          <div className="max-w-lg w-full border border-border rounded-lg p-6 bg-surface-muted">
            <h1 className="text-lg font-semibold mb-2">Something went wrong</h1>
            <p className="text-fg-muted mb-4 text-sm">
              The application hit an unexpected error. Reload the page to try again.
            </p>
            <pre className="text-xs overflow-auto max-h-40 p-3 bg-surface border border-border rounded">
              {this.state.error.message}
            </pre>
            <button
              className="mt-4 px-3 py-2 rounded bg-accent text-accent-fg text-sm"
              onClick={() => window.location.reload()}
            >
              Reload
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}