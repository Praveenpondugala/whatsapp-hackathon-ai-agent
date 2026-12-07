import { Area, AreaChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

// Colors are the theme's CSS variables (styles.css): the categorical slots in fixed order, plus critical.
const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
const CRITICAL = "var(--critical)";
const AXIS = { fontSize: 12, fill: "var(--muted)" };
const GRID = "var(--border)";
// WhatsApp delivery statuses, most to least complete; "failed" always wears the critical color.
const DELIVERY = [
  { key: "read", label: "Read", color: SERIES[0] },
  { key: "delivered", label: "Delivered", color: SERIES[1] },
  { key: "sent", label: "Sent", color: SERIES[2] },
  { key: "accepted", label: "Accepted by WhatsApp", color: SERIES[3] },
  { key: "failed", label: "Failed", color: CRITICAL },
];
const shortDate = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

/** Registrations per day (stats.registrations_by_day): one series, so the title names it and there's no legend. */
export function RegistrationTrend({ days }) {
  const total = days.reduce((n, d) => n + d.count, 0);
  return (
    <section className="card chart-card">
      <div className="chart-head">
        <h3>Registrations</h3>
        <span className="muted small">{total} in the last {days.length} days</span>
      </div>
      <ResponsiveContainer width="100%" height={200}>
        <AreaChart data={days} margin={{ top: 8, right: 8, bottom: 0, left: -20 }}>
          <defs>
            <linearGradient id="reg-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={SERIES[0]} stopOpacity={0.25} />
              <stop offset="100%" stopColor={SERIES[0]} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={GRID} vertical={false} />
          <XAxis dataKey="date" tickFormatter={shortDate} tick={AXIS} tickLine={false} axisLine={false} interval="preserveStartEnd" minTickGap={24} />
          <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} />
          <Tooltip labelFormatter={shortDate} formatter={(v) => [v, "Registered"]} />
          <Area type="monotone" dataKey="count" stroke={SERIES[0]} strokeWidth={2} fill="url(#reg-fill)" activeDot={{ r: 5 }} />
        </AreaChart>
      </ResponsiveContainer>
    </section>
  );
}

/** Outgoing WhatsApp messages by delivery status (stats.delivery), with a legend that carries the counts. */
export function DeliveryDonut({ delivery }) {
  const data = DELIVERY.map((d) => ({ ...d, value: delivery[d.key] || 0 })).filter((d) => d.value);
  const total = data.reduce((n, d) => n + d.value, 0);
  return (
    <section className="card chart-card">
      <div className="chart-head">
        <h3>Message delivery</h3>
        <span className="muted small">{total} sent by the bot</span>
      </div>
      {!total ? <p className="muted empty">Delivery appears here once the bot sends messages on WhatsApp.</p> : (
        <div className="donut">
          <ResponsiveContainer width={160} height={160}>
            <PieChart>
              <Pie data={data} dataKey="value" nameKey="label" innerRadius={50} outerRadius={75} paddingAngle={1} stroke="var(--card)" strokeWidth={2}>
                {data.map((d) => <Cell key={d.key} fill={d.color} />)}
              </Pie>
              <Tooltip formatter={(v, name) => [`${v} (${Math.round((v / total) * 100)}%)`, name]} />
            </PieChart>
          </ResponsiveContainer>
          <ul className="legend">
            {data.map((d) => (
              <li key={d.key}>
                <span className="swatch" style={{ background: d.color }} />
                {d.label}
                <b>{d.value}</b>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/** A part-of-whole headline (e.g. 80 of 120 in a team), drawn as a meter. */
export function Meter({ label, value, total, onClick }) {
  const pct = total ? Math.round((value / total) * 100) : 0;
  return (
    <button className="meter" onClick={onClick}>
      <span className="meter-label">{label}</span>
      <span className="meter-value"><b>{value}</b> of {total} · {pct}%</span>
      <span className="meter-track" role="meter" aria-valuemin={0} aria-valuemax={total} aria-valuenow={value} aria-label={label}>
        <span className="meter-fill" style={{ width: `${pct}%` }} />
      </span>
    </button>
  );
}
