import { useEffect, useRef, useState } from "react";
import { QRCodeCanvas, QRCodeSVG } from "qrcode.react";
import { api } from "../api.js";
import useQuestionSets from "../hooks/useQuestionSets.js";
import { DEFAULT_QR_MESSAGE, QR_MESSAGE_MAX, useAppSettings, useRunner } from "../ui.jsx";
import { DeliveryDonut, Meter, RegistrationTrend } from "../components/DashboardCharts.jsx";
import { plural } from "../store.js";
import { leadersChoose } from "../teams.js";


/** What needs doing next, most urgent first, worked out from the dashboard stats. */
function nextSteps(s) {
  const steps = [];
  const teamsWithout = s.teams - s.teams_with_problem;
  if (!s.whatsapp_configured) steps.push({ text: "Connect WhatsApp so participants can message the bot.", page: "settings", action: "Open Settings" });
  if (!s.active_template) steps.push({ text: "Registration is closed: no registration template is active.", page: "templates", action: "Open templates" });
  if (s.problem_proposals) steps.push({ text: `${plural(s.problem_proposals, "problem statement")} proposed by teams ${s.problem_proposals === 1 ? "is" : "are"} waiting for your approval.`, page: "problems", action: "Review" });
  if (!s.live && s.registered) steps.push({ text: `${plural(s.registered, "person")} registered. Go live when you're ready to start team formation.`, page: "golive", action: "Go live" });
  if (s.live && s.without_team) steps.push({ text: `${plural(s.without_team, "registered person")} ${s.without_team === 1 ? "has" : "have"} no team yet.`, page: "golive", action: "Send a reminder" });
  if (teamsWithout > 0) steps.push({ text: `${plural(teamsWithout, "team")} ${teamsWithout === 1 ? "has" : "have"} no problem statement.`, page: "problems", action: leadersChoose(s.problem_mode) ? "Ask leaders" : "Assign" });
  if (!s.documents) steps.push({ text: "Upload documents so the bot can answer participants' questions.", page: "knowledge", action: "Add documents" });
  return steps;
}

function NextSteps({ stats, go }) {
  const steps = nextSteps(stats);
  return (
    <section className="card next-steps">
      <h3>Next steps</h3>
      {!steps.length ? <p className="muted">✅ All set. Nothing needs your attention right now.</p> : (
        <ol>
          {steps.map((s) => (
            <li key={s.text}>
              <span>{s.text}</span>
              <button className="btn small" onClick={() => go(s.page)}>{s.action} →</button>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

export default function DashboardPage({ go, onLogout }) {
  const { settings, save } = useAppSettings();
  const run = useRunner(onLogout);
  const number = settings.whatsapp_number || "";
  const storedMessage = settings.qr_message || DEFAULT_QR_MESSAGE;
  const setStoredMessage = (qr_message) => run(() => save({ qr_message }), "QR message saved. Download the QR code again.");
  const [stats, setStats] = useState(null);
  useEffect(() => {
    const load = () => api.stats().then(setStats).catch(() => {});
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);
  const { sets: questions, loading: setsLoading } = useQuestionSets({ onAuthError: onLogout });

  const digits = number.replace(/\D/g, "");
  const QR_MESSAGE = storedMessage.trim() || DEFAULT_QR_MESSAGE;
  const qrUrl = digits ? `https://wa.me/${digits}?text=${encodeURIComponent(QR_MESSAGE)}` : "";

  return (
    <div className="page">
      <div className="page-head dash-head">
        <div>
          <h2>Welcome back 👋</h2>
          <p className="muted small">Here's how {settings.event_name || settings.app_name} is going.</p>
        </div>
        <span className="spacer" />
        <button className="btn" onClick={() => go("candidates")}>View candidates</button>
        <button className="btn" onClick={() => go("golive")}>Go Live</button>
        <button className="btn primary" onClick={() => go("questions")}>+ New question set</button>
      </div>
      <div className="dash-grid">
        <section className="card qr-card">
          <h2>Scan to register</h2>
          {qrUrl ? (
            <>
              <div className="qr-box">
                <QRCodeSVG value={qrUrl} size={220} marginSize={2} />
              </div>
              <QrMessageEditor value={QR_MESSAGE} onSave={setStoredMessage} digits={digits} />
              <QrShare url={qrUrl} digits={digits} />
            </>
          ) : (
            <div className="qr-placeholder">QR code appears here once you add your WhatsApp Business Number in Settings.</div>
          )}
          <button className="btn" onClick={() => go("settings")}>
            {qrUrl ? "Edit number or message" : "Open Settings"}
          </button>
        </section>

        <section className="stats">
          <Stat label="Registered candidates" value={stats ? stats.registered : "…"} onClick={() => go("candidates")} />
          <Stat
            label={stats?.live ? `Live · ${stats.without_team} without a team` : "Team formation (go live)"}
            value={stats ? (stats.live ? "🟢 Live" : "Not live") : "…"}
            onClick={() => go("golive")}
          />
          <Stat label="Teams" value={stats?.teams ?? "…"} onClick={() => go("teams")} />
          <Stat label="Knowledge base documents" value={stats?.documents ?? "…"} onClick={() => go("knowledge")} />
          <Stat label="Active template" value={stats ? stats.active_template || "None (closed)" : "…"} onClick={() => go("templates")} />
          <Stat label="Draft question sets" value={setsLoading ? "…" : questions.filter((q) => q.status === "draft").length} onClick={() => go("questions")} />
          <Stat label="Sent question sets" value={setsLoading ? "…" : questions.filter((q) => q.status === "sent").length} onClick={() => go("questions")} />
        </section>
      </div>
      {stats && (
        <div className="dash-insights">
          <NextSteps stats={stats} go={go} />
          <section className="card meters">
            <h3>Progress</h3>
            <Meter label="Registered people in a team" value={stats.registered - stats.without_team} total={stats.registered} onClick={() => go("teams")} />
            <Meter label="Teams with a problem statement" value={stats.teams_with_problem} total={stats.teams} onClick={() => go("problems")} />
          </section>
          <RegistrationTrend days={stats.registrations_by_day} />
          <DeliveryDonut delivery={stats.delivery} />
        </div>
      )}
    </div>
  );
}

/** Shows the pre-filled message and lets the admin change it in place. */
function QrMessageEditor({ value, onSave, digits }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);

  const save = (e) => {
    e.preventDefault();
    onSave(draft.trim() || DEFAULT_QR_MESSAGE);
    setEditing(false);
  };

  if (!editing)
    return (
      <div className="qr-message">
        <p className="muted small">
          Opens WhatsApp chat with <span className="mono">+{digits}</span> with this message pre-filled:
        </p>
        <div className="qr-message-text">“{value}”</div>
        <button className="btn small" onClick={() => (setDraft(value), setEditing(true))}>✏️ Edit message</button>
      </div>
    );

  return (
    <form className="qr-message" onSubmit={save}>
      <textarea
        className="qr-message-input"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        maxLength={QR_MESSAGE_MAX}
        placeholder={DEFAULT_QR_MESSAGE}
        rows={3}
        autoFocus
      />
      <span className="muted small">
        {draft.length}/{QR_MESSAGE_MAX} · The QR code changes with the message, so download it again after saving.
      </span>
      <div className="qr-actions">
        <button className="btn small primary">Save</button>
        <button type="button" className="btn small" onClick={() => setEditing(false)}>Cancel</button>
        {draft.trim() !== DEFAULT_QR_MESSAGE && (
          <button type="button" className="btn small" onClick={() => setDraft(DEFAULT_QR_MESSAGE)}>Use default</button>
        )}
      </div>
    </form>
  );
}

/** Download the QR code (PNG for print / slides, SVG for posters) and copy or share the registration link. */
function QrShare({ url, digits }) {
  const canvasWrap = useRef(null);
  const svgWrap = useRef(null);
  const [copied, setCopied] = useState(false);
  const fileName = `whatsapp-registration-qr-${digits}`;

  const download = (href, ext) => {
    const a = Object.assign(document.createElement("a"), { href, download: `${fileName}.${ext}` });
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const downloadPng = () => {
    const canvas = canvasWrap.current?.querySelector("canvas");
    if (canvas) download(canvas.toDataURL("image/png"), "png");
  };

  const downloadSvg = () => {
    const svg = svgWrap.current?.querySelector("svg");
    if (!svg) return;
    const xml = new XMLSerializer().serializeToString(svg);
    const href = URL.createObjectURL(new Blob([xml], { type: "image/svg+xml" }));
    download(href, "svg");
    setTimeout(() => URL.revokeObjectURL(href), 1000);
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
    } catch {
      // clipboard API blocked (e.g. plain http): fall back to selecting the text
      const input = document.getElementById("qr-link");
      input?.select();
      document.execCommand?.("copy");
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const share = async () => {
    const text = `Register for the hackathon on WhatsApp: ${url}`;
    if (navigator.share) {
      try {
        await navigator.share({ title: "Hackathon registration", text: "Register for the hackathon on WhatsApp", url });
      } catch {
        /* cancelled */
      }
    } else {
      window.open(`https://wa.me/?text=${encodeURIComponent(text)}`, "_blank", "noopener");
    }
  };

  return (
    <div className="qr-share">
      <div className="qr-actions">
        <button className="btn small" onClick={downloadPng}>⬇ PNG</button>
        <button className="btn small" onClick={downloadSvg}>⬇ SVG</button>
      </div>
      <div className="qr-link">
        <input id="qr-link" readOnly value={url} onFocus={(e) => e.target.select()} aria-label="Registration link" />
        <button className="btn small" onClick={copy}>{copied ? "✓ Copied" : "Copy"}</button>
        <button className="btn small primary" onClick={share}>Share</button>
      </div>
      {/* Hidden high-resolution renders used for the downloads */}
      <div ref={canvasWrap} hidden>
        <QRCodeCanvas value={url} size={1024} marginSize={4} />
      </div>
      <div ref={svgWrap} hidden>
        <QRCodeSVG value={url} size={1024} marginSize={4} />
      </div>
    </div>
  );
}

function Stat({ label, value, onClick }) {
  return (
    <button className="card stat" onClick={onClick}>
      {/* Words (e.g. a template name) use a smaller size than counts so they don't wrap into a wall of text. */}
      <div className={`stat-value ${typeof value === "number" ? "" : "text"}`}>{value}</div>
      <div className="muted">{label}</div>
    </button>
  );
}
