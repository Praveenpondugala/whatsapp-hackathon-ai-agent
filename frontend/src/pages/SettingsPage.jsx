import { useEffect, useState } from "react";
import { api } from "../api.js";
import Accounts from "../components/Accounts.jsx";
import AuditLog from "../components/AuditLog.jsx";
import { DEFAULT_APP_NAME, DEFAULT_QR_MESSAGE, QR_MESSAGE_MAX, useAppSettings, useRunner } from "../ui.jsx";

const PHONE_RE = /^\+?\d{8,15}$/;
const normalizePhone = (v) => v.replace(/[\s()-]/g, "");

/** Name, event and QR code settings, shared by every admin (stored on the server). */
function GeneralSettings({ onLogout }) {
  const { settings, save } = useAppSettings();
  const run = useRunner(onLogout);
  const [form, setForm] = useState(settings);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setForm(settings);
  }, [settings]);

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const number = normalizePhone(form.whatsapp_number || "");
  const errors = {
    app_name: !form.app_name?.trim() ? "Enter a name." : "",
    event_name: !form.event_name?.trim() ? "Enter the event's name." : "",
    whatsapp_number: number && !PHONE_RE.test(number) ? "Use the full number with country code, e.g. +91 98765 43210." : "",
    qr_message: !form.qr_message?.trim() ? "Enter a message." : "",
  };
  const invalid = Object.values(errors).some(Boolean);
  const dirty =
    form.app_name?.trim() !== settings.app_name ||
    form.event_name?.trim() !== settings.event_name ||
    number !== settings.whatsapp_number ||
    form.qr_message?.trim() !== settings.qr_message;

  const submit = async (e) => {
    e.preventDefault();
    if (invalid) return;
    setSaving(true);
    await run(
      () => save({ app_name: form.app_name.trim(), event_name: form.event_name.trim(), whatsapp_number: number, qr_message: form.qr_message.trim() }),
      "Settings saved for all admins."
    );
    setSaving(false);
  };

  return (
    <form className="card settings" onSubmit={submit} noValidate>
      <h3>General</h3>
      <Field label="App name" hint="Shown in the sidebar, the sign-in screen and the browser tab." error={errors.app_name}>
        <input value={form.app_name || ""} onChange={set("app_name")} placeholder={DEFAULT_APP_NAME} maxLength={60} />
      </Field>
      <Field
        label="Event name"
        hint="Used in WhatsApp messages wherever {event} appears: the registration welcome and confirmation, the go-live message, and the assistant's answers."
        error={errors.event_name}
      >
        <input value={form.event_name || ""} onChange={set("event_name")} placeholder="e.g. City Tech Summit 2027" maxLength={80} />
      </Field>

      <h3>Registration QR code</h3>
      <Field
        label="WhatsApp Business number"
        hint="The number participants message. The dashboard QR code and share link open a chat with it."
        error={errors.whatsapp_number}
      >
        <input value={form.whatsapp_number || ""} onChange={set("whatsapp_number")} placeholder="+91 98765 43210" inputMode="tel" />
      </Field>
      <Field
        label="Pre-filled message"
        hint={`Typed into WhatsApp for the participant when they scan the QR code. Any message starts registration. ${(form.qr_message || "").length}/${QR_MESSAGE_MAX}`}
        error={errors.qr_message}
      >
        <input value={form.qr_message || ""} onChange={set("qr_message")} placeholder={DEFAULT_QR_MESSAGE} maxLength={QR_MESSAGE_MAX} />
      </Field>

      <div className="composer-actions">
        <button type="button" className="btn" disabled={!dirty || saving} onClick={() => setForm(settings)}>Discard</button>
        <button className="btn primary" disabled={!dirty || invalid || saving}>{saving ? "Saving…" : "Save"}</button>
      </div>
    </form>
  );
}

/** Backend configuration read from the .env file (secrets never leave the server). */
function SystemStatus({ onLogout }) {
  const run = useRunner(onLogout);
  const [status, setStatus] = useState(null);
  useEffect(() => {
    run(api.appSettings).then((s) => s && setStatus(s));
  }, [run]);
  if (!status) return <p className="muted">Loading…</p>;
  return (
    <section className="card settings">
      <h3>System status</h3>
      <p className="muted small">Configured in the backend <span className="mono">.env</span> file (tokens and secrets never appear here).</p>
      <dl className="status-list">
        <Status label="WhatsApp Cloud API" value={status.whatsapp_configured ? "Connected" : "Not configured"} ok={status.whatsapp_configured} />
        <Status
          label="Webhook signature check"
          value={status.webhook_signature_check ? "On" : "Off: set WHATSAPP_APP_SECRET"}
          ok={status.webhook_signature_check}
        />
        <Status
          label="AI answers"
          value={status.llm_providers.length ? status.llm_providers.join(" → ") : "No LLM key: answers use the best document excerpt"}
          ok={status.llm_providers.length > 0}
        />
      </dl>
    </section>
  );
}

const SECTIONS = [
  { key: "general", label: "General", hint: "Name, event, QR code", Component: GeneralSettings },
  { key: "accounts", label: "Accounts & roles", hint: "Organisers and judges", Component: Accounts },
  { key: "audit", label: "Audit log", hint: "Who did what, when", Component: AuditLog },
  { key: "status", label: "System status", hint: "WhatsApp, webhook, AI", Component: SystemStatus },
];
const SETTINGS_PAGE = "settings";
// "#settings/audit" opens a section directly (a link or a refresh lands on it).
const sectionsFor = (role) => (role === "demo" ? SECTIONS.filter((s) => s.key !== "accounts" && s.key !== "audit") : SECTIONS);
const sectionFromHash = (role) => {
  const key = window.location.hash.slice(1).split("/")[1];
  const list = sectionsFor(role);
  return list.some((s) => s.key === key) ? key : list[0].key;
};

/** Settings, one section at a time. Shared by every admin; secrets stay in the backend .env, never here. */
export default function SettingsPage({ onLogout, role }) {
  const sections = sectionsFor(role);
  const [section, setSection] = useState(() => sectionFromHash(role));
  const open = (key) => {
    setSection(key);
    window.history.replaceState(null, "", `#${SETTINGS_PAGE}/${key}`);
  };
  const { Component } = sections.find((s) => s.key === section);
  return (
    <div className="page">
      <div className="page-head">
        <h2>Settings</h2>
        <span className="muted small">Shared by every admin.</span>
      </div>
      <div className="settings-layout">
        <nav className="subnav" aria-label="Settings sections">
          {sections.map((s) => (
            <button key={s.key} className={section === s.key ? "on" : ""} aria-current={section === s.key ? "page" : undefined} onClick={() => open(s.key)}>
              <b>{s.label}</b>
              <span className="muted small">{s.hint}</span>
            </button>
          ))}
        </nav>
        <div className="settings-body">
          <Component onLogout={onLogout} />
        </div>
      </div>
    </div>
  );
}

function Field({ label, hint, error, children }) {
  return (
    <label className="field">
      {label}
      {children}
      {error ? <span className="field-error">{error}</span> : <span className="hint">{hint}</span>}
    </label>
  );
}

function Status({ label, value, ok }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>
        <span className={`dot ${ok ? "ok" : "warn"}`} aria-hidden /> {value}
      </dd>
    </>
  );
}
