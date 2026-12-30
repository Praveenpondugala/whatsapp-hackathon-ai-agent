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
      <ResponsiveContainer width="100%" height={300}>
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
          <Area type="monotone" dataKey="count" stroke={SERIES[0]} strokeWidth={2} fill="url(#reg-fill)" activeDot={{ r: 5 }} isAnimationActive={false} />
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

/** The shape of a series inside a headline tile: no axes, the tile's number says the value. */
export function Sparkline({ data }) {
  return (
    <ResponsiveContainer width="100%" height={34}>
      <AreaChart data={data} margin={{ top: 3, right: 0, bottom: 0, left: 0 }}>
        <Area type="monotone" dataKey="count" stroke="var(--tone)" strokeWidth={2} fill="var(--tone)" fillOpacity={0.12} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

/** How many people get from one stage to the next, as bars relative to the first stage. */
export function Funnel({ steps, go }) {
  const top = steps[0]?.value || 0;
  return (
    <section className="card funnel">
      <div className="chart-head">
        <h3>Sign-up funnel</h3>
        <span className="muted small">share of everyone who started</span>
      </div>
      {steps.map((s) => {
        const pct = top ? Math.round((s.value / top) * 100) : 0;
        return (
          <button key={s.label} className="funnel-step" onClick={() => go(s.page)}>
            <span className="funnel-label">{s.label}</span>
            <span className="funnel-num"><b>{s.value}</b> · {pct}%</span>
            <span className="funnel-track"><span style={{ width: `${pct}%` }} /></span>
          </button>
        );
      })}
    </section>
  );
}
