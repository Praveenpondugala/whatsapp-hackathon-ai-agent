import { useState } from "react";
import { api } from "../api.js";
import { useAppSettings } from "../ui.jsx";

const REMEMBER_KEY = "hackathon:login-username"; // only the username is remembered, never the password

export default function Login({ onLogin }) {
  const { event_name: eventName, demo, demo_username: demoUser, demo_password: demoPass } = useAppSettings().settings;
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
            <strong className="login-company-name">Turnout</strong>
          </div>

          <div className="login-pitch">
            <h1>{eventName || "Fill the room, one message at a time."}</h1>
            <p>Registrations, announcements and teams for your event, all on WhatsApp.</p>
            <div className="login-chat" aria-hidden>
              <span className="login-msg out">Register me</span>
              <span className="login-msg in">Great! What is your full name?</span>
              <span className="login-msg out">Asha Rao</span>
              <span className="login-msg in">You're in, Asha. See you there 🎉</span>
            </div>
          </div>

          <ul className="login-points">
            <li>QR code sign-up</li>
            <li>Bulk announcements</li>
            <li>Live leaderboard</li>
          </ul>
        </aside>

        <main className="login-main">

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
        </main>
      </div>
    </div>
  );
}
