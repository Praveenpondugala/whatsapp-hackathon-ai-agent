import WaText from "../components/WaText.jsx";
import WaTextarea from "../components/WaTextarea.jsx";
import { LIVE_MESSAGE_MAX } from "../teams.js";
import { useCallback, useEffect, useState } from "react";
import { api, AuthError } from "../api.js";
import { fmtDate } from "../store.js";
import { useConfirm } from "../ui.jsx";
import JobProgress from "../components/JobProgress.jsx";
import { isRunning, waitForJob } from "../jobs.js";

/** Phase 2: put the hackathon live, which asks every registered participant to create or join a team. */
export default function GoLivePage({ go, onLogout }) {
  const confirm = useConfirm();
  const [live, setLive] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);

  const onError = useCallback((err) => (err instanceof AuthError ? onLogout?.() : setError(err.message)), [onLogout]);

  const apply = (d) => {
    setLive(d);
    setMessage(d.message);
  };

  useEffect(() => {
    api.live().then(apply).catch(onError);
    const t = setInterval(() => api.live().then((d) => setLive((old) => ({ ...d, message: old?.message ?? d.message }))).catch(() => {}), 15000);
    return () => clearInterval(t);
  }, [onError]);

  const run = async (fn) => {
    setBusy(true);
    setError("");
    try {
      const d = await fn();
      apply(d);
      if (d.push) {
        await waitForJob(d.push, setResult); // the push runs in the background: follow its progress
        apply(await api.live()); // counts after the push
      }
    } catch (err) {
      onError(err);
    } finally {
      setBusy(false);
    }
  };

  if (!live) return <div className="page"><p className="muted">Loading…</p></div>;

  const preview = message.replaceAll("{event}", live.event_name);
  const dirty = message !== live.message;

  const goLive = async () => {
    if (!(await confirm({ title: "Go live?", message: `The message will be sent on WhatsApp to ${live.without_team} registered participant(s) without a team.`, confirmLabel: "🚀 Go live" }))) return;
    run(() => api.goLive(message));
  };

  return (
    <div className="page">
      <div className="page-head">
        <h2>Go Live</h2>
        <span className="muted small">Phase 2: team formation</span>
      </div>
      {error && <div className="error">{error}</div>}

      <div className="stack">
        <section className="card">
          <div className="live-status">
            <span className={`live-dot ${live.live ? "on" : ""}`} />
            <h3 style={{ margin: 0 }}>{live.live ? "Team formation is open" : "Not live yet"}</h3>
            {live.live && live.since && <span className="muted small">since {fmtDate(live.since)}</span>}
          </div>
          <p className="muted small">
            {live.registered} registered · {live.without_team} without a team · {live.teams} team{live.teams === 1 ? "" : "s"}
            {" · "}
            <a href="#teams" onClick={(e) => (e.preventDefault(), go("teams"))}>View teams</a>
          </p>
          {!live.whatsapp_configured && (
            <div className="callout">WhatsApp isn't configured on the backend, so messages can't be sent. Use Test Bot to try the flow.</div>
          )}

          <div className="composer-actions" style={{ justifyContent: "flex-start", gap: "0.5rem", flexWrap: "wrap" }}>
            {!live.live ? (
              <button className="btn primary" disabled={busy || !live.whatsapp_configured} onClick={goLive}>
                🚀 Go live &amp; send to {live.without_team}
              </button>
            ) : (
              <>
                <button
                  className="btn primary"
                  disabled={busy || !live.whatsapp_configured || !live.without_team}
                  onClick={async () => (await confirm({ title: "Send reminder?", message: `The message will be sent again to ${live.without_team} participant(s) without a team.`, confirmLabel: "Send" })) && run(api.remindLive)}
                >
                  Remind {live.without_team} without a team
                </button>
                <button
                  className="btn danger"
                  disabled={busy}
                  onClick={async () => (await confirm({ title: "Close team formation?", message: "Existing teams stay. Nobody can create or join a team until you go live again.", confirmLabel: "Close", danger: true })) && run(api.stopLive)}
                >
                  Close team formation
                </button>
              </>
            )}
          </div>

          {isRunning(result) && <JobProgress job={result} />}
          {result && !isRunning(result) && (
            <div className="callout push-result">
              <span>✅ Sent: <b>{result.sent}</b></span>
              {result.via_template > 0 && <span>📨 Via template: <b>{result.via_template}</b></span>}
              <span>❌ Failed: <b>{result.failed}</b></span>
              {result.failed > 0 && <span className="muted small">{(result.failed_names || []).join(", ")}</span>}
              {result.outside_window > 0 && (
                <span className="muted small">
                  ⚠️ <b>{result.outside_window}</b> haven't messaged in the last 24 hours, so WhatsApp will probably not
                  deliver to them: {(result.outside_window_names || []).join(", ")}
                  {result.outside_window > (result.outside_window_names || []).length ? " …" : ""}. Ask them to send any
                  message to the bot, then tap Remind.
                </span>
              )}
            </div>
          )}
        </section>

        <section className="card">
          <h3>Message</h3>
          <div className="dash-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
            <div>
              <WaTextarea className="live-message" value={message} onChange={setMessage} maxLength={LIVE_MESSAGE_MAX} aria-label="Go-live message" />
              <p className="muted small">
                <code>{"{event}"}</code> becomes “{live.event_name}”. The two buttons are added automatically.
              </p>
              <div className="composer-actions" style={{ justifyContent: "flex-start", gap: "0.5rem" }}>
                <button className="btn" disabled={busy || !dirty} onClick={() => run(() => api.saveLiveMessage(message))}>Save message</button>
                <button className="btn" disabled={busy || message === live.default_message} onClick={() => setMessage(live.default_message)}>Use default</button>
              </div>
            </div>
            <div className="wa-preview">
              <div className="bubble"><div className="bubble-text"><WaText text={preview} /></div></div>
              <div className="wa-button">Create new team</div>
              <div className="wa-button">Join a team</div>
            </div>
          </div>
          <p className="muted small">
            WhatsApp only delivers button messages within 24 hours of the participant's last message.{" "}
            {live.template_name ? (
              <>Older chats get the approved template <span className="mono">{live.template_name}</span> instead; their reply then gets the buttons.</>
            ) : (
              <>To reach older chats, set an approved template in <span className="mono">WHATSAPP_REENGAGEMENT_TEMPLATE_NAME</span>.</>
            )}{" "}
            People who register after you go live get the buttons right after registering.
          </p>
        </section>

        <TeamSize onError={onError} />
      </div>
    </div>
  );
}

const FIELDS = [
  { key: "team_min_members", label: "Minimum members", help: "Teams with fewer members are shown as “needs members”." },
  { key: "team_max_members", label: "Maximum members", help: "Nobody can join a team that already has this many members." },
];

function TeamSize({ onError }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");

  const apply = (d) => {
    setData(d);
    setForm(d.values);
  };

  useEffect(() => {
    api.teamSettings().then(apply).catch(onError);
  }, [onError]);

  if (!form) return null;

  const dirty = FIELDS.some((f) => Number(form[f.key]) !== data.values[f.key]);
  const atDefaults = FIELDS.every((f) => data.values[f.key] === data.defaults[f.key]);

  const run = async (fn, ok) => {
    setSaving(true);
    setNotice("");
    try {
      apply(await fn());
      setNotice(ok);
    } catch (err) {
      onError(err);
    } finally {
      setSaving(false);
    }
  };

  const save = (e) => {
    e.preventDefault();
    const values = Object.fromEntries(FIELDS.map((f) => [f.key, Number(form[f.key])]));
    run(() => api.saveTeamSettings(values), "Saved. The bot uses the new team size immediately.");
  };

  return (
    <section className="card">
      <h3>Team size</h3>
      <form className="settings-grid" onSubmit={save}>
        {FIELDS.map((f) => (
          <label key={f.key} className="setting">
            <span className="setting-label">{f.label}</span>
            <input type="number" step={1} min={1} max={50} value={form[f.key]} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
            <span className="muted small">{f.help} Default: {data.defaults[f.key]}.</span>
          </label>
        ))}
        <div className="settings-actions">
          <button className="btn primary" disabled={!dirty || saving}>Save</button>
          <button type="button" className="btn" disabled={!dirty || saving} onClick={() => setForm(data.values)}>Discard</button>
          <button type="button" className="btn" disabled={atDefaults || saving} onClick={() => run(api.resetTeamSettings, "Reset to defaults.")}>
            Reset to defaults
          </button>
          {notice && <span className="muted small">{notice}</span>}
        </div>
      </form>
    </section>
  );
}
