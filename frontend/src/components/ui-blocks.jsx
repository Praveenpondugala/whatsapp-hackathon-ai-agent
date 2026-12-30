import Icon from "./icons.jsx";

/** A headline number. Clickable when it leads somewhere; children are its trend line or bar. */
export function Kpi({ tone = "blue", icon, label, value, delta, note, onClick, children }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag className={`card kpi ${tone}`} onClick={onClick}>
      <span className="kpi-top">
        <span className="kpi-label">{label}</span>
        <span className="kpi-icon"><Icon name={icon} size={17} /></span>
      </span>
      <span className="kpi-value">
        {value ?? "\u2026"}
        {!!delta && <span className={`kpi-delta ${delta > 0 ? "up" : "down"}`} title="Compared with the week before">{delta > 0 ? "+" : "\u2212"}{Math.abs(delta)}</span>}
      </span>
      {note && <span className="kpi-note">{note}</span>}
      {children && <span className="kpi-visual">{children}</span>}
    </Tag>
  );
}

export function Bar({ value, total }) {
  return (
    <span className="kpi-bar"><span style={{ width: `${total ? Math.round((value / total) * 100) : 0}%` }} /></span>
  );
}

export function Avatar({ name }) {
  const initials = (name || "?").split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();
  return <span className="feed-avatar" aria-hidden>{initials}</span>;
}

/** What a list shows before it has anything, with the way to fill it. */
export function Empty({ icon, title, text, children }) {
  return (
    <div className="blank">
      <span className="blank-icon"><Icon name={icon} size={22} /></span>
      <strong>{title}</strong>
      {text && <p className="muted small">{text}</p>}
      {children}
    </div>
  );
}
