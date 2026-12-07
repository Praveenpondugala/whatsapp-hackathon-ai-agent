import { Component } from "react";

const RELOAD_FLAG = "hackathon:chunk-reload";

/** True for "a code chunk failed to download" errors, which happen when a new deploy replaced the old files. */
export const isChunkLoadError = (err) =>
  /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Loading chunk .* failed|ChunkLoadError/i.test(
    String(err?.message || err)
  );

/** Reload once to pick up a new deploy; returns false if we already tried (avoids a reload loop). */
export function reloadForNewVersion() {
  try {
    if (sessionStorage.getItem(RELOAD_FLAG)) return false;
    sessionStorage.setItem(RELOAD_FLAG, "1");
  } catch {
    /* storage unavailable: reload anyway */
  }
  window.location.reload();
  return true;
}

/** Clears the reload guard once the app has rendered fine. */
export function markAppHealthy() {
  try {
    sessionStorage.removeItem(RELOAD_FLAG);
  } catch {
    /* ignore */
  }
}

/**
 * Catches render errors so one broken page never blanks the whole app.
 * `variant="page"` renders an inline card (sidebar stays usable); `variant="app"` renders a full-screen fallback.
 * Change `resetKey` (e.g. the current page) to clear the error.
 */
export default class ErrorBoundary extends Component {
  state = { error: null };

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    if (isChunkLoadError(error) && reloadForNewVersion()) return;
    // Keep the details in the console for support; the UI shows a friendly message.
    console.error("[ui] Unhandled render error", error, info?.componentStack);
  }

  componentDidUpdate(prev) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    const chunk = isChunkLoadError(error);
    const title = chunk ? "A new version is available" : "Something went wrong";
    const message = chunk
      ? "The dashboard was updated while you had it open. Reload to continue."
      : "This screen hit an unexpected error. Your data is safe. Try again, or reload the page if it keeps happening.";

    const body = (
      <div className="card error-state" role="alert">
        <div className="error-state-icon" aria-hidden>!</div>
        <h2>{title}</h2>
        <p className="muted">{message}</p>
        {!chunk && error?.message && (
          <details className="error-details">
            <summary className="small">Technical details</summary>
            <pre>{String(error.message)}</pre>
          </details>
        )}
        <div className="dialog-actions">
          {!chunk && (
            <button className="btn" onClick={() => this.setState({ error: null })}>
              Try again
            </button>
          )}
          <button className="btn primary" onClick={() => window.location.reload()}>
            Reload page
          </button>
        </div>
      </div>
    );

    return this.props.variant === "app" ? <div className="fullscreen-center">{body}</div> : body;
  }
}
