import { useEffect, useRef, useState } from "react";
import { QRCodeCanvas, QRCodeSVG } from "qrcode.react";
import { api } from "../api.js";
import { DEFAULT_QR_MESSAGE, QR_MESSAGE_MAX, useAppSettings, useRunner } from "../ui.jsx";
import { DeliveryDonut, Funnel, RegistrationTrend, Sparkline } from "../components/DashboardCharts.jsx";
import Icon from "../components/icons.jsx";
import { plural } from "../store.js";
import { leadersChoose } from "../teams.js";


/** What needs doing next, most urgent first, worked out from the dashboard stats. */
function nextSteps(s) {
  const steps = [];
  const teamsWithout = s.teams - s.teams_with_problem;
  if (!s.whatsapp_configured) steps.push({ text: "Connect WhatsApp so participants can message the bot.", page: "settings", action: "Open Settings" });
  if (!s.active_template) steps.push({ text: "Registration is closed: no registration template is active.", page: "templates", action: "Open templates" });
  if (s.problem_proposals) steps.push({ text: `${plural(s.problem_proposals, "problem statement")} proposed by teams ${s.problem_proposals === 1 ? "is" : "are"} waiting for your approval.`, page: "problems", action: "Review" });
  if (!s.live && s.registered) steps.push({ text: `${s.registered === 1 ? "1 person" : `${s.registered} people`} registered. Go live when you're ready to start team formation.`, page: "golive", action: "Go live" });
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
      {!steps.length ? <p className="muted">All set. Nothing needs your attention right now.</p> : (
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
  const [recent, setRecent] = useState(null);
  useEffect(() => {
    const load = () => {
      api.stats().then(setStats).catch(() => {});
      api.users({ limit: 7 }).then((r) => setRecent(r.items)).catch(() => {});
    };
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, []);
  const digits = number.replace(/\D/g, "");
  const QR_MESSAGE = storedMessage.trim() || DEFAULT_QR_MESSAGE;
  const qrUrl = digits ? `https://wa.me/${digits}?text=${encodeURIComponent(QR_MESSAGE)}` : "";

  const days = stats?.registrations_by_day || [];
  const sum = (list) => list.reduce((n, d) => n + d.count, 0);
  const week = sum(days.slice(-7));
  const before = sum(days.slice(-14, -7));
  // running total, so the headline sparkline shows growth rather than daily noise
  let running = (stats?.registered || 0) - sum(days);
  const growth = days.map((d) => ({ date: d.date, count: (running += d.count) }));
  const inTeam = stats ? stats.registered - stats.without_team : 0;
  const delivery = stats?.delivery || {};
  const messages = Object.values(delivery).reduce((n, v) => n + v, 0);
  const reached = (delivery.delivered || 0) + (delivery.read || 0);
  const pct = (value, total) => (total ? Math.round((value / total) * 100) : 0);

  return (
    <div className="page">
      <div className="page-head dash-head">
        <div>
          <h2>{settings.event_name || settings.app_name}</h2>
          <p className="muted small">
            <span className={`status-pill ${stats?.live ? "on" : ""}`}>{stats?.live ? "Team formation open" : "Taking registrations"}</span>
            {new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}
          </p>
        </div>
        <span className="spacer" />
        <button className="btn" onClick={() => go("templates")}>Edit registration form</button>
        <button className="btn primary" onClick={() => go("announcements")}>Send announcement</button>
      </div>

      <section className="kpis">
        <Kpi tone="blue" icon="users" label="Registered" value={stats?.registered} onClick={() => go("candidates")}
          delta={stats && week - before} note={`${week} this week`}>
          <Sparkline data={growth} />
        </Kpi>
        <Kpi tone="violet" icon="rocket" label="New today" value={stats?.registered_today} onClick={() => go("candidates")}
          note={`${stats?.pending ?? 0} still filling the form`}>
          <Sparkline data={days} />
        </Kpi>
        <Kpi tone="green" icon="teams" label="Teams" value={stats?.teams} onClick={() => go("teams")}
          note={`${pct(inTeam, stats?.registered)}% of people are in one`}>
          <Bar value={inTeam} total={stats?.registered} />
        </Kpi>
        <Kpi tone="amber" icon="chat" label="Messages reached" value={stats && (messages ? `${pct(reached, messages)}%` : "0")}
          onClick={() => go("announcements")} note={messages ? `${reached} of ${messages} sent` : "Nothing sent yet"}>
          <Bar value={reached} total={messages} />
        </Kpi>
      </section>

      {stats && (
        <div className="dash-row wide">
          <RegistrationTrend days={days} />
          <RecentFeed people={recent} go={go} />
        </div>
      )}

      {stats && (
        <div className="dash-row">
          <Funnel steps={[
            { label: "Started the form", value: stats.registered + stats.pending, page: "candidates" },
            { label: "Registered", value: stats.registered, page: "candidates" },
            { label: "In a team", value: inTeam, page: "teams" },
          ]} go={go} />
          <NextSteps stats={stats} go={go} />
        </div>
      )}

      <div className="dash-row">
        <section className="card qr-card">
          <h3>Scan to register</h3>
          {qrUrl ? (
            <>
              <div className="qr-box">
                <QRCodeSVG value={qrUrl} size={200} marginSize={2} />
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
        {stats && <DeliveryDonut delivery={stats.delivery} />}
      </div>
    </div>
  );
}

function Kpi({ tone, icon, label, value, delta, note, onClick, children }) {
  return (
    <button className={`card kpi ${tone}`} onClick={onClick}>
      <span className="kpi-top">
        <span className="kpi-label">{label}</span>
        <span className="kpi-icon"><Icon name={icon} size={17} /></span>
      </span>
      <span className="kpi-value">
        {value ?? "…"}
        {!!delta && <span className={`kpi-delta ${delta > 0 ? "up" : "down"}`} title="Compared with the week before">{delta > 0 ? "+" : "−"}{Math.abs(delta)}</span>}
      </span>
      <span className="kpi-note">{note}</span>
      <span className="kpi-visual">{children}</span>
    </button>
  );
}

function Bar({ value, total }) {
  return (
    <span className="kpi-bar"><span style={{ width: `${total ? Math.round((value / total) * 100) : 0}%` }} /></span>
  );
}

const ago = (iso) => {
  const min = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (min < 60) return min < 1 ? "now" : `${min}m ago`;
  return min < 1440 ? `${Math.floor(min / 60)}h ago` : `${Math.floor(min / 1440)}d ago`;
};

function RecentFeed({ people, go }) {
  return (
    <section className="card feed">
      <div className="chart-head">
        <h3>Recent registrations</h3>
        <button className="link-btn small" onClick={() => go("candidates")}>View all</button>
      </div>
      {!people?.length ? <p className="muted empty">{people ? "Nobody has registered yet." : "Loading…"}</p> : (
        <ul>
          {people.map((p) => (
            <li key={p.id}>
              <span className="feed-avatar" aria-hidden>{(p.name || "?").split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase()}</span>
              <span className="feed-who">
                <strong>{p.name || `+${p.phone}`}</strong>
                <span>{p.team_name || "No team yet"}</span>
              </span>
              {p.registered_at && <span className="muted small">{ago(p.registered_at)}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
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
        <button className="btn small" onClick={() => (setDraft(value), setEditing(true))}>Edit message</button>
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
    const text = `Register on WhatsApp: ${url}`;
    if (navigator.share) {
      try {
        await navigator.share({ title: "Event registration", text: "Register on WhatsApp", url });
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
        <button className="btn small" onClick={downloadPng}>PNG</button>
        <button className="btn small" onClick={downloadSvg}>SVG</button>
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
