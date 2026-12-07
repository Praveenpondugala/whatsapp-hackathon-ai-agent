import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { fmtDate } from "../store.js";
import { useRunner } from "../ui.jsx";
import Pager from "./Pager.jsx";

const PAGE_SIZE = 50; // mirrors backend schemas.AUDIT_PAGE_DEFAULT
const SEARCH_DEBOUNCE_MS = 300;
// Filter values mirror backend audit.KINDS.
const KINDS = [
  { value: "all", label: "Everything" },
  { value: "changes", label: "Changes" },
  { value: "sign_ins", label: "Sign-ins" },
  { value: "failed_sign_ins", label: "Failed sign-ins" },
];
const SIGN_IN = "sign in"; // backend audit.SIGN_IN
const SIGN_IN_FAILED = "sign in failed"; // backend audit.SIGN_IN_FAILED
const VERBS = { POST: "Added / sent", PUT: "Updated", PATCH: "Edited", DELETE: "Deleted" };
const ADMIN_PREFIX = "/api/admin/";

/** "PUT /api/admin/teams/3/feedback" -> { verb: "Updated", where: "teams › 3 › feedback" }. */
function describe(action) {
  if (action === SIGN_IN) return { verb: "Signed in", where: "", tone: "ok" };
  if (action === SIGN_IN_FAILED) return { verb: "Failed sign-in", where: "", tone: "warn" };
  const [method, path = ""] = action.split(" ");
  return { verb: VERBS[method] || method, where: path.replace(ADMIN_PREFIX, "").split("/").join(" › "), tone: "" };
}

/** Sign-ins and every dashboard change, newest first: filtered and paged on the server. */
export default function AuditLog({ onLogout }) {
  const run = useRunner(onLogout);
  const [filters, setFilters] = useState({ actor: "", kind: "all", search: "" });
  const [search, setSearch] = useState(""); // typed text, applied after a pause
  const [page, setPage] = useState(0);
  const [data, setData] = useState(null);

  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => (f.search === search ? f : { ...f, search })), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [search]);
  useEffect(() => setPage(0), [filters]);

  const load = useCallback(async () => {
    const d = await run(() => api.audit({ ...filters, search: filters.search.trim(), limit: PAGE_SIZE, offset: page * PAGE_SIZE }));
    if (d) setData(d);
  }, [run, filters, page]);
  useEffect(() => {
    load();
  }, [load]);

  const set = (k) => (e) => setFilters({ ...filters, [k]: e.target.value });
  const filtered = filters.actor || filters.kind !== "all" || filters.search;

  return (
    <section className="card settings">
      <div className="chart-head">
        <h3>Audit log</h3>
        <span className="muted small">{data ? `${data.total} ${filtered ? "matching" : "events"}` : "Loading…"}</span>
      </div>
      <div className="toolbar">
        <select value={filters.actor} onChange={set("actor")} aria-label="Who">
          <option value="">Everyone</option>
          {(data?.actors || []).map((a) => <option key={a} value={a}>{a}</option>)}
        </select>
        <div className="seg" role="radiogroup" aria-label="Kind of event">
          {KINDS.map((k) => (
            <button type="button" key={k.value} role="radio" aria-checked={filters.kind === k.value}
              className={filters.kind === k.value ? "on" : ""} onClick={() => setFilters({ ...filters, kind: k.value })}>
              {k.label}
            </button>
          ))}
        </div>
        <input className="search" type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search, e.g. teams or feedback" aria-label="Search the audit log" />
        <button className="btn" onClick={load}>Refresh</button>
      </div>
      {data && !data.items.length ? (
        <p className="muted empty">{filtered ? "Nothing matches these filters." : "Nothing yet. Sign-ins and changes appear here."}</p>
      ) : data && (
        <div className="table-wrap">
          <table>
            <thead><tr><th>When</th><th>Who</th><th>What</th><th>Where</th><th>IP</th></tr></thead>
            <tbody>
              {data.items.map((e) => {
                const d = describe(e.action);
                return (
                  <tr key={e.id}>
                    <td className="small nowrap">{fmtDate(e.created_at)}</td>
                    <td>{e.actor}</td>
                    <td>{d.tone ? <span className={`badge ${d.tone}`}>{d.verb}</span> : d.verb}</td>
                    <td className="mono small">{d.where || <span className="muted">—</span>}</td>
                    <td className="mono small">{e.ip || "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {data && <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}
    </section>
  );
}
