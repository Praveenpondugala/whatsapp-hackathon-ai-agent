import { useState } from "react";
import { api } from "../api.js";
import { useAppSettings } from "../ui.jsx";

const REMEMBER_KEY = "hackathon:login-username"; // only the username is remembered, never the password

const Icon = ({ d }) => (
  <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    {d.map((p) => <path key={p} d={p} />)}
  </svg>
);

const HIGHLIGHTS = [
  [["M21 11.5a8.4 8.4 0 0 1-12.4 7.4L3 21l2.1-5.6A8.4 8.4 0 1 1 21 11.5z"], "Registrations on WhatsApp", "Candidates register by messaging your number or scanning the QR code."],
  [["M9 11l3 3 8-8", "M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9"], "Question sets", "Send questions, collect answers and see who got them right."],
  [["M8 21h8", "M12 17v4", "M7 4h10v5a5 5 0 0 1-10 0V4z", "M17 6h3a3 3 0 0 1-3 5", "M7 6H4a3 3 0 0 0 3 5"], "Teams & leaderboard", "Track teams, responses and scores in one place."],
];

export default function Login({ onLogin }) {
  const { app_name: appName, event_name: eventName, demo, demo_username: demoUser, demo_password: demoPass } = useAppSettings().settings;
  const remembered = localStorage.getItem(REMEMBER_KEY) || "";
  const [username, setUsername] = useState(remembered);
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(!!remembered);
  const [showPassword, setShowPassword] = useState(false);
  const [capsLock, setCapsLock] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    const user = username.trim();
    if (!user || !password) return setError(!user ? "Enter your username." : "Enter your password.");
    setError("");
    setLoading(true);
    try {
      const { access_token } = await api.login(user, password);
      if (remember) localStorage.setItem(REMEMBER_KEY, user);
      else localStorage.removeItem(REMEMBER_KEY);
      onLogin(access_token);
    } catch (err) {
      setError(err.message);
      setPassword("");
      setLoading(false);
    }
  };

  // Public demo: one click signs in with the read-only demo account the server shows on this screen.
  const tryDemo = async () => {
    setError("");
    setLoading(true);
    try {
      const { access_token } = await api.login(demoUser, demoPass);
      onLogin(access_token);
    } catch (err) {
      setError(err.message);
      setLoading(false);
    }
  };

  const onKey = (e) => setCapsLock(!!e.getModifierState?.("CapsLock"));

  return (
    <div className="login-wrap">
      <div className="login-shell">
        <aside className="login-side">
          <div className="login-company">
            <img src="/logo.svg" alt="" className="login-logo" />
            <div>
              <strong className="login-company-name">Hackathon AI Agent</strong>
              <span className="login-tagline">Runs your event on WhatsApp</span>
            </div>
          </div>
          <h1>{eventName || appName}</h1>
          <p className="login-event">Organiser portal</p>
          <ul className="login-highlights">
            {HIGHLIGHTS.map(([icon, title, text]) => (
              <li key={title}>
                <span className="login-hl-icon"><Icon d={icon} /></span>
                <span>
                  <strong>{title}</strong>
                  <span className="muted small">{text}</span>
                </span>
              </li>
            ))}
          </ul>
          <p className="login-copy">WhatsApp Hackathon AI Agent</p>
        </aside>

        <form className="login" onSubmit={submit} noValidate>
          {demo && (
            <div className="login-demo">
              <strong>Live demo</strong>
              <span className="small">
                Look around the organiser dashboard with sample data, chat with the bot in the Test Bot page and try the
                knowledge-base playground. It is read-only: nothing you do changes the sample event.
              </span>
              <button type="button" className="btn primary" onClick={tryDemo} disabled={loading}>
                {loading ? "Opening…" : "Open the demo"}
              </button>
            </div>
          )}

          <div>
            <h2>{demo ? "Organiser sign-in" : "Welcome back"}</h2>
            <p className="muted small">Sign in to manage registrations, questions and teams.</p>
          </div>

          {error && (
            <div className="login-error" role="alert">
              <span aria-hidden>⚠️</span> {error}
            </div>
          )}

          <label className="field">
            <span>Username</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              autoFocus={!remembered}
              placeholder="Your admin username"
              autoCapitalize="none"
              spellCheck={false}
            />
          </label>

          <label className="field">
            <span>Password</span>
            <span className="password-box">
              <input
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                onKeyDown={onKey}
                onKeyUp={onKey}
                onBlur={() => setCapsLock(false)}
                autoComplete="current-password"
                autoFocus={!!remembered}
                placeholder="Your password"
              />
              <button
                type="button"
                className="password-toggle"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </span>
            {capsLock && <span className="caps-warning">⇪ Caps Lock is on</span>}
          </label>

          <label className="login-remember">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            Remember my username on this device
          </label>

          <button className="btn primary login-submit" disabled={loading}>
            {loading ? <><span className="spinner" aria-hidden /> Signing in…</> : "Sign in"}
          </button>

          <p className="muted small login-help">
            Forgot your password? Contact your event administrator.
          </p>
        </form>
      </div>
    </div>
  );
}
