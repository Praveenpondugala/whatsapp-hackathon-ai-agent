import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { fmtDate } from "../store.js";
import { useConfirm, useRunner } from "../ui.jsx";

const PASSWORD_MIN = 12; // mirrors backend schemas.ACCOUNT_PASSWORD_MIN
const ROLES = { admin: "Admin: everything", judge: "Judge: teams and feedback only" };
const BLANK = { username: "", password: "", role: "judge" };

/** Dashboard accounts besides the owner account from the backend .env. Admins only. */
export default function Accounts({ onLogout }) {
  const run = useRunner(onLogout);
  const confirm = useConfirm();
  const [accounts, setAccounts] = useState([]);
  const [form, setForm] = useState(BLANK);

  const load = useCallback(async () => {
    const a = await run(api.accounts);
    if (a) setAccounts(a);
  }, [run]);
  useEffect(() => {
    load();
  }, [load]);

  const add = async (e) => {
    e.preventDefault();
    if (await run(() => api.addAccount(form), `${form.username} can now sign in.`)) {
      setForm(BLANK);
      load();
    }
  };
  const remove = async (a) => {
    if (!(await confirm({ title: `Remove ${a.username}?`, message: "They are signed out at once.", confirmLabel: "Remove", danger: true }))) return;
    await run(() => api.deleteAccount(a.id), `${a.username} removed.`);
    load();
  };

  return (
    <section className="card settings">
      <h3>Accounts</h3>
      <p className="muted small">The owner account from the backend <span className="mono">.env</span> always has full access. Add an account for each organiser or judge, so the audit log shows who did what.</p>
      {accounts.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Username</th><th>Role</th><th>Added</th><th></th></tr></thead>
            <tbody>
              {accounts.map((a) => (
                <tr key={a.id}>
                  <td>{a.username}</td>
                  <td>{a.role === "admin" ? "Admin" : "Judge"}</td>
                  <td className="small">{fmtDate(a.created_at)}</td>
                  <td className="actions"><button className="btn small danger" onClick={() => remove(a)}>Remove</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <form className="member-form" onSubmit={add}>
        <input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} placeholder="Username" required minLength={3} maxLength={64} pattern="[A-Za-z0-9._@\-]+" title="Letters, digits and . _ @ -" />
        <input value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} placeholder={`Password (${PASSWORD_MIN}+ characters)`} type="password" required minLength={PASSWORD_MIN} autoComplete="new-password" />
        <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} aria-label="Role">
          {Object.entries(ROLES).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
        <button className="btn small primary">Add account</button>
      </form>
    </section>
  );
}
