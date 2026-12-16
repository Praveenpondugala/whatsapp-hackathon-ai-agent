import { useCallback, useEffect, useRef, useState } from "react";
import { sessionUser } from "../api.js";
import { useAppSettings } from "../ui.jsx";
import ErrorBoundary from "./ErrorBoundary.jsx";
import Icon from "./icons.jsx";
import DashboardPage from "../pages/DashboardPage.jsx";
import CandidatesPage from "../pages/CandidatesPage.jsx";
import QuestionsPage from "../pages/QuestionsPage.jsx";
import ResponsesPage from "../pages/ResponsesPage.jsx";
import LeaderboardPage from "../pages/LeaderboardPage.jsx";
import TeamsPage from "../pages/TeamsPage.jsx";
import ProblemsPage from "../pages/ProblemsPage.jsx";
import TemplatesPage from "../pages/TemplatesPage.jsx";
import SettingsPage from "../pages/SettingsPage.jsx";
import GoLivePage from "../pages/GoLivePage.jsx";
import AnnouncementsPage from "../pages/AnnouncementsPage.jsx";
import KnowledgeBasePage from "../pages/KnowledgeBasePage.jsx";
import TestBotPage from "../pages/TestBotPage.jsx";

// Sidebar, grouped by what the organiser is doing.
const NAV = [
  { group: "Overview", items: [{ key: "dashboard", label: "Dashboard", icon: "dashboard" }] },
  {
    group: "Event",
    items: [
      { key: "candidates", label: "Registered Candidates", icon: "users" },
      { key: "teams", label: "Teams", icon: "teams" },
      { key: "problems", label: "Problem Statements", icon: "form" },
      { key: "golive", label: "Go Live", icon: "rocket" },
      { key: "announcements", label: "Announcements", icon: "megaphone" },
    ],
  },
  {
    group: "Questions",
    items: [
      { key: "questions", label: "Questions", icon: "questions" },
      { key: "responses", label: "Responses", icon: "responses" },
      { key: "leaderboard", label: "Leaderboard", icon: "trophy" },
    ],
  },
  {
    group: "WhatsApp bot",
    items: [
      { key: "templates", label: "Registration Template", icon: "form" },
      { key: "knowledge", label: "Knowledge Base", icon: "book" },
      { key: "tester", label: "Test Bot", icon: "chat" },
    ],
  },
  { group: "Admin", items: [{ key: "settings", label: "Settings", icon: "settings" }] },
];
const NAV_ITEMS = NAV.flatMap((g) => g.items.map((i) => ({ ...i, group: g.group })));

const PAGES = {
  dashboard: DashboardPage,
  candidates: CandidatesPage,
  questions: QuestionsPage,
  responses: ResponsesPage,
  leaderboard: LeaderboardPage,
  golive: GoLivePage,
  announcements: AnnouncementsPage,
  teams: TeamsPage,
  problems: ProblemsPage,
  knowledge: KnowledgeBasePage,
  tester: TestBotPage,
  templates: TemplatesPage,
  settings: SettingsPage,
};

const pageFromHash = () => {
  const saved = window.location.hash.slice(1).split("/")[0];
  return PAGES[saved] ? saved : "dashboard";
};

// Pages a judge sees (the server allows judges only team and feedback routes).
const JUDGE_PAGES = ["teams"];
// The demo role may open every page; the server still blocks every change it isn't allowed to make.
const visibleNav = (role) =>
  role === "admin" || role === "demo" ? NAV : NAV.map((g) => ({ ...g, items: g.items.filter((i) => JUDGE_PAGES.includes(i.key)) })).filter((g) => g.items.length);

export default function Shell({ onLogout }) {
  const { username: user, role } = sessionUser();
  const nav = visibleNav(role);
  const allowed = (key) => nav.some((g) => g.items.some((i) => i.key === key));
  const [page, setPage] = useState(() => (allowed(pageFromHash()) ? pageFromHash() : nav[0].items[0].key));
  const [menuOpen, setMenuOpen] = useState(false);
  const [userMenu, setUserMenu] = useState(false);
  const userMenuRef = useRef(null);
  const { app_name: appName, event_name: eventName } = useAppSettings().settings;

  const go = useCallback((key) => {
    setPage(key);
    setMenuOpen(false);
    setUserMenu(false);
    if (window.location.hash.slice(1).split("/")[0] !== key) window.location.hash = key;
    window.scrollTo(0, 0);
  }, []);

  // Browser back / forward buttons move between pages.
  useEffect(() => {
    const onHash = () => allowed(pageFromHash()) && setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // Escape closes the mobile menu and the user menu; a click outside closes the user menu.
  useEffect(() => {
    if (!menuOpen && !userMenu) return undefined;
    const onKey = (e) => e.key === "Escape" && (setMenuOpen(false), setUserMenu(false));
    const onClick = (e) => userMenuRef.current && !userMenuRef.current.contains(e.target) && setUserMenu(false);
    window.addEventListener("keydown", onKey);
    window.addEventListener("mousedown", onClick);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("mousedown", onClick);
    };
  }, [menuOpen, userMenu]);

  // The browser tab shows the page too.
  const current = NAV_ITEMS.find((n) => n.key === page);
  useEffect(() => {
    document.title = `${current?.label || "Dashboard"} · ${appName}`;
  }, [current, appName]);

  const Page = PAGES[page];
  const initial = (user[0] || "A").toUpperCase();

  return (
    <div className="shell">
      <aside className={`sidebar ${menuOpen ? "open" : ""}`} aria-label="Main navigation">
        <div className="brand">
          <img src="/logo.svg" alt="" className="brand-logo" />
          <div className="brand-text">
            <strong>Hackathon AI Agent</strong>
            <span title={eventName || appName}>{eventName || appName}</span>
          </div>
        </div>

        <nav>
          {nav.map((g) => (
            <div className="nav-group" key={g.group}>
              <span className="nav-group-label">{g.group}</span>
              {g.items.map((n) => (
                <button
                  key={n.key}
                  className={`nav-item ${page === n.key ? "active" : ""}`}
                  onClick={() => go(n.key)}
                  aria-current={page === n.key ? "page" : undefined}
                >
                  <span className="nav-icon"><Icon name={n.icon} /></span>
                  {n.label}
                </button>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-user">
          <span className="avatar" aria-hidden>{initial}</span>
          <span className="sidebar-user-text">
            <strong>{user}</strong>
            <span>Administrator</span>
          </span>
          <button className="icon-btn" onClick={onLogout} title="Log out" aria-label="Log out">
            <Icon name="logout" />
          </button>
        </div>
      </aside>
      {menuOpen && <div className="sidebar-backdrop" onClick={() => setMenuOpen(false)} />}

      <main className="main">
        <header className="topbar">
          <button className="icon-btn menu-btn" onClick={() => setMenuOpen(true)} aria-label="Open menu">
            <Icon name="menu" size={20} />
          </button>
          <nav className="crumbs" aria-label="Breadcrumb">
            <span>{current?.group}</span>
            <span className="crumb-sep" aria-hidden>/</span>
            <strong>{current?.label}</strong>
          </nav>
          <span className="spacer" />
          {eventName && (
            <span className="event-pill" title="Event name (change it in Settings)">
              <span className="dot" aria-hidden /> {eventName}
            </span>
          )}
          {page !== "tester" && (
            <button className="btn small topbar-action" onClick={() => go("tester")} title="Try the WhatsApp bot without sending real messages">
              <Icon name="chat" size={16} /> <span>Test bot</span>
            </button>
          )}
          <div className="user-menu" ref={userMenuRef}>
            <button className="user-btn" onClick={() => setUserMenu((v) => !v)} aria-haspopup="menu" aria-expanded={userMenu}>
              <span className="avatar small" aria-hidden>{initial}</span>
              <span className="user-btn-name">{user}</span>
              <Icon name="chevron" size={16} />
            </button>
            {userMenu && (
              <div className="user-dropdown" role="menu">
                <div className="user-dropdown-head">
                  <strong>{user}</strong>
                  <span className="muted small">{role === "demo" ? "Demo visitor (read-only)" : "Administrator"}</span>
                </div>
                <button role="menuitem" onClick={() => go("settings")}><Icon name="settings" size={16} /> Settings</button>
                <button role="menuitem" className="danger" onClick={onLogout}><Icon name="logout" size={16} /> Log out</button>
              </div>
            )}
          </div>
        </header>
        {role === "demo" && (
          <div className="demo-banner" role="note">
            <b>Read-only demo.</b> Browse every page, chat with the bot in <b>Test Bot</b> and try the <b>Knowledge base</b>{" "}
            playground. Changes are blocked. Source code and setup steps are in the project's GitHub README.
          </div>
        )}
        {/* One page failing shows an error card here; the sidebar keeps working. Navigating resets it. */}
        <ErrorBoundary resetKey={page}>
          <Page go={go} onLogout={onLogout} role={role} />
        </ErrorBoundary>
      </main>
    </div>
  );
}
