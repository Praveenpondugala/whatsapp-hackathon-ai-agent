import { useEffect, useState } from "react";
import { api, AuthError } from "../api.js";
import { fmtDate } from "../store.js";
import useCandidates, { USERS_PAGE_DEFAULT } from "../hooks/useCandidates.js";
import DownloadButtons from "../components/DownloadButtons.jsx";
import Pager from "../components/Pager.jsx";
import { useConfirm, useToast } from "../ui.jsx";
import { Avatar, Empty, Kpi } from "../components/ui-blocks.jsx";

export default function CandidatesPage({ onLogout }) {
  const confirm = useConfirm();
  const toast = useToast();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("registered");
  const [page, setPage] = useState(0);
  const { candidates, total, loading, error, reload } = useCandidates({ status, search, page, onAuthError: onLogout });
  useEffect(() => setPage(0), [status, search]);
  const [editing, setEditing] = useState(null); // { id, name, email, studentId }
  const [stats, setStats] = useState(null);
  useEffect(() => {
    api.stats().then(setStats).catch(() => {});
  }, [total]);

  // Answers to custom template questions become extra columns.
  const extraCols = [...new Set(candidates.flatMap((c) => Object.keys(c.extra)))];
  const colCount = 8 + extraCols.length;

  const fail = (err) => (err instanceof AuthError ? onLogout() : toast.error(err));

  const remove = async (c) => {
    if (!(await confirm({ title: `Delete ${c.name || "+" + c.phone}?`, message: "Their registration, team membership and WhatsApp chat history will be deleted.", confirmLabel: "Delete", danger: true }))) return;
    try {
      await api.deleteUser(c.id);
      reload();
    } catch (err) {
      fail(err);
    }
  };

  const save = async (e) => {
    e.preventDefault();
    try {
      await api.editUser(editing.id, { name: editing.name, email: editing.email, student_id: editing.studentId });
      setEditing(null);
      reload();
    } catch (err) {
      fail(err);
    }
  };

  return (
    <div className="page">
      <div className="page-head">
        <h2>Registrations</h2>
        <span className="muted small">{total} {status === "registered" ? "registered" : "found"} · updates every 10s</span>
        <span className="spacer" />
        <DownloadButtons fetchFile={(format) => api.exportUsers(format, { status, search })} disabled={!total} onLogout={onLogout} />
      </div>
      <section className="kpis">
        <Kpi icon="users" label="Registered" value={stats?.registered} />
        <Kpi tone="violet" icon="rocket" label="New today" value={stats?.registered_today} />
        <Kpi tone="amber" icon="form" label="Still filling the form" value={stats?.pending} onClick={() => setStatus("pending")} />
        <Kpi tone="green" icon="teams" label="Without a team" value={stats?.without_team} />
      </section>
      <section className="card">
        <div className="toolbar">
          <input className="search" placeholder="Search name, phone, email or student ID…" value={search} onChange={(e) => setSearch(e.target.value)} />
          <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter">
            <option value="registered">Registered</option>
            <option value="pending">In progress</option>
            <option value="all">All</option>
          </select>
          <button className="btn" onClick={reload} disabled={loading}>Refresh</button>
        </div>
        {error && <div className="error">{error}</div>}
        {!candidates.length ? (
          <Empty icon="users" title={loading ? "Loading…" : search ? "No matches" : "No registrations yet"}
            text={loading || search ? "" : "People who register on WhatsApp appear here."} />
        ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Phone No</th>
                <th>Email</th>
                <th>Student ID</th>
                <th>Team</th>
                <th>Role</th>
                {extraCols.map((k) => <th key={k}>{k}</th>)}
                <th>{status === "registered" ? "Registered" : "Status"}</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((c) =>
                editing?.id === c.id ? (
                  <tr key={c.id}>
                    <td colSpan={colCount}>
                      <form className="member-form" onSubmit={save}>
                        <input value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} placeholder="Name" />
                        <input value={editing.email} onChange={(e) => setEditing({ ...editing, email: e.target.value })} placeholder="Email" type="email" />
                        <input value={editing.studentId} onChange={(e) => setEditing({ ...editing, studentId: e.target.value })} placeholder="Student ID" />
                        <button className="btn small primary">Save</button>
                        <button type="button" className="btn small" onClick={() => setEditing(null)}>Cancel</button>
                      </form>
                    </td>
                  </tr>
                ) : (
                  <tr key={c.id}>
                    <td><span className="person"><Avatar name={c.name} />{c.name || <span className="muted">—</span>}</span></td>
                    <td className="mono">{c.phone}</td>
                    <td>{c.email || <span className="muted">—</span>}</td>
                    <td className="mono">{c.studentId || <span className="muted">—</span>}</td>
                    <td>{c.teamName || <span className="muted">—</span>}</td>
                    <td>{c.teamName ? (c.isLeader ? <span className="badge ok">Leader</span> : "Member") : <span className="muted">—</span>}</td>
                    {extraCols.map((k) => <td key={k}>{c.extra[k] || <span className="muted">—</span>}</td>)}
                    <td className="small">
                      {c.registered ? <span title={fmtDate(c.registeredAt)}>{new Date(c.registeredAt).toLocaleDateString(undefined, { day: "numeric", month: "short" })}</span> : <span className="badge warn">In progress</span>}
                    </td>
                    <td className="actions">
                      <button className="btn small" onClick={() => setEditing({ id: c.id, name: c.name, email: c.email, studentId: c.studentId })}>Edit</button>
                      <button className="btn small danger" onClick={() => remove(c)}>Delete</button>
                    </td>
                  </tr>
                )
              )}
            </tbody>
          </table>
        </div>
        )}
        <Pager page={page} pageSize={USERS_PAGE_DEFAULT} total={total} onPage={setPage} />
      </section>
    </div>
  );
}
