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

// Sidebar sections; a section with more than one page shows them as tabs.
const NAV = [
  { key: "overview", label: "Overview", icon: "dashboard", items: [{ key: "dashboard", label: "Overview" }] },
  {
    key: "people", label: "People", icon: "users",
    items: [
      { key: "candidates", label: "Registrations" },
      { key: "teams", label: "Teams" },
      { key: "problems", label: "Problem statements" },
    ],
  },
  {
    key: "messages", label: "Messages", icon: "megaphone",
    items: [
      { key: "announcements", label: "Announcements" },
      { key: "golive", label: "Team formation" },
    ],
  },
  {
    key: "activities", label: "Activities", icon: "questions",
    items: [
      { key: "questions", label: "Questions" },
      { key: "responses", label: "Responses" },
      { key: "leaderboard", label: "Leaderboard" },
    ],
  },
  {
    key: "assistant", label: "Assistant", icon: "chat",
    items: [
      { key: "templates", label: "Registration form" },
      { key: "knowledge", label: "Knowledge base" },
      { key: "tester", label: "Test bot" },
    ],
  },
  { key: "admin", label: "Settings", icon: "settings", items: [{ key: "settings", label: "Settings" }] },
];
const NAV_ITEMS = NAV.flatMap((g) => g.items.map((i) => ({ ...i, group: g.label })));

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
  const section = nav.find((g) => g.items.some((i) => i.key === page));
  useEffect(() => {
    document.title = `${current?.label || "Overview"} · ${appName}`;
  }, [current, appName]);

  const Page = PAGES[page];
  const initial = (user[0] || "A").toUpperCase();

  return (
    <div className="shell">
      <aside className={`sidebar ${menuOpen ? "open" : ""}`} aria-label="Main navigation">
        <div className="brand">
          <img src="/logo.svg" alt="" className="brand-logo" />
          <div className="brand-text">
            <strong>Turnout</strong>
            <span title={eventName || appName}>{eventName || appName}</span>
          </div>
        </div>

        <nav>
          {nav.map((g) => (
            <button
              key={g.key}
              className={`nav-item ${section?.key === g.key ? "active" : ""}`}
              onClick={() => go(g.items[0].key)}
              aria-current={section?.key === g.key ? "page" : undefined}
            >
              <span className="nav-icon"><Icon name={g.icon} /></span>
              {g.label}
            </button>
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
          <strong className="topbar-title">{section?.label}</strong>
          <span className="spacer" />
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
        {section?.items.length > 1 && (
          <nav className="section-tabs" aria-label={section.label}>
            {section.items.map((i) => (
              <button key={i.key} className={page === i.key ? "on" : ""} onClick={() => go(i.key)} aria-current={page === i.key ? "page" : undefined}>
                {i.label}
              </button>
            ))}
          </nav>
        )}
        {/* One page failing shows an error card here; the sidebar keeps working. Navigating resets it. */}
        <ErrorBoundary resetKey={page}>
          <Page go={go} onLogout={onLogout} role={role} />
        </ErrorBoundary>
      </main>
    </div>
  );
}
