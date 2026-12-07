import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api.js";
import { jobOutcome, waitForJob } from "./jobs.js";

/* ------------------------------------------------------------------ *
 * Toasts and confirm dialogs (replace window.alert / window.confirm)  *
 * ------------------------------------------------------------------ */

const UIContext = createContext(null);
const TOAST_MS = 4000;

export function UIProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const [dialog, setDialog] = useState(null);
  const nextId = useRef(1);

  const dismiss = useCallback((id) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const push = useCallback(
    (kind, message) => {
      const id = nextId.current++;
      setToasts((t) => [...t.slice(-3), { id, kind, message }]);
      setTimeout(() => dismiss(id), kind === "error" ? TOAST_MS * 2 : TOAST_MS);
    },
    [dismiss]
  );

  const toast = useMemo(
    () => ({
      success: (m) => push("success", m),
      error: (m) => push("error", m instanceof Error ? m.message : m),
      info: (m) => push("info", m),
    }),
    [push]
  );

  /** confirm({ title, message, confirmLabel, danger }) -> Promise<boolean> */
  const confirm = useCallback(
    (opts) =>
      new Promise((resolve) => {
        const o = typeof opts === "string" ? { message: opts } : opts;
        setDialog({ ...o, resolve });
      }),
    []
  );

  /** prompt({ title, message, label, defaultValue, confirmLabel, maxLength }) -> Promise<string|null> */
  const prompt = useCallback(
    (opts) =>
      new Promise((resolve) => {
        const o = typeof opts === "string" ? { title: opts } : opts;
        setDialog({ confirmLabel: "OK", ...o, input: true, resolve });
      }),
    []
  );

  const dialogRef = useRef(dialog);
  dialogRef.current = dialog;
  const close = useCallback((result) => {
    dialogRef.current?.resolve(result);
    setDialog(null);
  }, []);

  const value = useMemo(() => ({ toast, confirm, prompt }), [toast, confirm, prompt]);

  return (
    <UIContext.Provider value={value}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`} onClick={() => dismiss(t.id)} title="Dismiss">
            <span className="toast-icon" aria-hidden>{t.kind === "success" ? "✓" : t.kind === "error" ? "!" : "i"}</span>
            <span className="toast-text">{String(t.message ?? "")}</span>
          </div>
        ))}
      </div>
      {dialog && <ConfirmDialog {...dialog} onClose={close} />}
    </UIContext.Provider>
  );
}

function ConfirmDialog({
  title = "Are you sure?",
  message,
  confirmLabel = "Confirm",
  danger = false,
  input = false,
  label,
  defaultValue = "",
  maxLength = 120,
  onClose,
}) {
  const okRef = useRef(null);
  const inputRef = useRef(null);
  const [value, setValue] = useState(defaultValue);
  const cancelValue = input ? null : false;

  useEffect(() => {
    const prev = document.activeElement;
    if (input) inputRef.current?.select();
    else okRef.current?.focus();
    const onKey = (e) => e.key === "Escape" && onClose(cancelValue);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prev?.focus?.(); // return focus to whatever opened the dialog
    };
  }, [onClose, input, cancelValue]);

  const submit = (e) => {
    e.preventDefault();
    if (input) {
      const v = value.trim();
      if (v) onClose(v);
    } else onClose(true);
  };

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose(cancelValue)}>
      <form
        className="card modal dialog"
        role={input ? "dialog" : "alertdialog"}
        aria-modal="true"
        aria-labelledby="dlg-title"
        onSubmit={submit}
      >
        <h3 id="dlg-title">{title}</h3>
        {message && <p className="muted">{message}</p>}
        {input && (
          <label className="field">
            {label}
            <input ref={inputRef} value={value} onChange={(e) => setValue(e.target.value)} maxLength={maxLength} required />
          </label>
        )}
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={() => onClose(cancelValue)}>Cancel</button>
          <button ref={okRef} className={`btn ${danger ? "danger-solid" : "primary"}`} disabled={input && !value.trim()}>
            {confirmLabel}
          </button>
        </div>
      </form>
    </div>
  );
}

export const useToast = () => useContext(UIContext).toast;
export const useConfirm = () => useContext(UIContext).confirm;
export const usePrompt = () => useContext(UIContext).prompt;

/* ------------------------------------------------------------------ *
 * App settings shared by all admins (stored on the server)            *
 * ------------------------------------------------------------------ */

export const DEFAULT_APP_NAME = "Hackathon";
export const DEFAULT_QR_MESSAGE = "Register for this hackathon";
export const QR_MESSAGE_MAX = 200;

const SettingsContext = createContext(null);

export function AppSettingsProvider({ children, authed }) {
  const [settings, setSettings] = useState({ app_name: DEFAULT_APP_NAME, whatsapp_number: "", qr_message: DEFAULT_QR_MESSAGE });
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    // The app name is public (login screen); the rest needs a session.
    const load = authed ? api.appSettings() : api.publicApp();
    load
      .then((s) => setSettings((old) => ({ ...old, ...s })))
      .catch(() => {})
      .finally(() => setLoaded(true));
  }, [authed]);

  const save = useCallback(async (patch) => {
    const s = await api.saveAppSettings(patch);
    setSettings(s);
    return s;
  }, []);

  useEffect(() => {
    if (!authed) document.title = `Sign in · ${settings.app_name || DEFAULT_APP_NAME}`; // signed in: the Shell names the page
  }, [settings.app_name, authed]);

  return <SettingsContext.Provider value={{ settings, save, loaded }}>{children}</SettingsContext.Provider>;
}

export const useAppSettings = () => useContext(SettingsContext);

/* ------------------------------------------------------------------ *
 * Small shared helpers                                                *
 * ------------------------------------------------------------------ */

/** Calls fn, shows errors as toasts (or logs out on an expired session). Returns fn's result or undefined. */
export function useRunner(onLogout) {
  const toast = useToast();
  return useCallback(
    async (fn, successMessage) => {
      try {
        const out = await fn();
        if (successMessage) toast.success(successMessage);
        return out;
      } catch (err) {
        if (err?.name === "AuthError") onLogout?.();
        else toast.error(err);
        return undefined;
      }
    },
    [toast, onLogout]
  );
}

/** Follow a background send (a job from the API) with a progress bar, then toast how it went. Returns { job, follow };
 * follow(job) resolves to the outcome ({ ok, text }), or undefined if following failed. */
export function useJobFollower() {
  const toast = useToast();
  const [job, setJob] = useState(null);
  const follow = useCallback(
    async (started) => {
      if (!started) return;
      try {
        const outcome = jobOutcome(await waitForJob(started, setJob));
        (outcome.ok ? toast.success : toast.error)(outcome.text);
        return outcome;
      } catch (err) {
        toast.error(err);
        return undefined;
      }
    },
    [toast]
  );
  return { job, follow };
}
