import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import JobProgress from "../components/JobProgress.jsx";
import WaText from "../components/WaText.jsx";
import WaTextarea from "../components/WaTextarea.jsx";
import { isRunning } from "../jobs.js";
import { plural } from "../store.js";
import {
  MAX_TEAMS_PER_PROBLEM, PROBLEM_DESCRIPTION_MAX, PROBLEM_MODES, PROBLEM_TITLE_MAX, REJECT_REASON_MAX, leadersChoose,
} from "../teams.js";
import { useConfirm, useJobFollower, useRunner } from "../ui.jsx";
import { Kpi } from "../components/ui-blocks.jsx";

const REFRESH_MS = 15000;
const BLANK = { title: "", description: "", max_teams: "" };
const toBody = (v) => ({ title: v.title.trim(), description: v.description.trim(), max_teams: v.max_teams === "" ? null : Number(v.max_teams) });

function ProblemForm({ value, onChange, onSubmit, onCancel, submitLabel }) {
  const set = (k) => (e) => onChange({ ...value, [k]: e.target.value });
  return (
    <form className="problem-form" onSubmit={onSubmit}>
      <input value={value.title} onChange={set("title")} placeholder="Title, e.g. Smart Campus" maxLength={PROBLEM_TITLE_MAX} aria-label="Title" required minLength={2} />
      <WaTextarea value={value.description} onChange={(description) => onChange({ ...value, description })} rows={2}
        placeholder="Description (optional): shown to the team on WhatsApp" maxLength={PROBLEM_DESCRIPTION_MAX} aria-label="Description" />
      <div className="problem-form-actions">
        <label className="inline-field">
          Max teams
          <input type="number" min={1} max={MAX_TEAMS_PER_PROBLEM} value={value.max_teams} onChange={set("max_teams")} placeholder="No limit" aria-label="Maximum teams" />
        </label>
        <span className="spacer" />
        {onCancel && <button type="button" className="btn small" onClick={onCancel}>Cancel</button>}
        <button className="btn small primary" disabled={value.title.trim().length < 2}>{submitLabel}</button>
      </div>
    </form>
  );
}

/** A team's own problem statement, waiting for approval: approve, or decline with a reason sent to the team. */
function Proposal({ p, act }) {
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");
  return (
    <li className="proposal">
      <div className="problem-text">
        <b>{p.title}</b> <span className="muted small">· proposed by {p.proposed_by || "a team"}</span>
        {p.description ? <div className="small"><WaText text={p.description} /></div> : <p className="muted small">No description.</p>}
      </div>
      {declining ? (
        <form className="decline-form" onSubmit={(e) => (e.preventDefault(), act(() => api.rejectProblem(p.id, reason.trim())))}>
          <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={REJECT_REASON_MAX} autoFocus
            placeholder="Reason (optional, sent to the team)" aria-label="Reason" />
          <button type="button" className="btn small" onClick={() => setDeclining(false)}>Cancel</button>
          <button className="btn small danger">Decline</button>
        </form>
      ) : (
        <div className="actions">
          <button className="btn small" onClick={() => setDeclining(true)}>Decline</button>
          <button className="btn small primary" onClick={() => act(() => api.approveProblem(p.id))}>Approve</button>
        </div>
      )}
    </li>
  );
}

/** Problem statements: how teams get one, proposals to approve, and the list teams pick from. */
export default function ProblemsPage({ go, onLogout }) {
  const run = useRunner(onLogout);
  const confirm = useConfirm();
  const { job, follow } = useJobFollower();
  const [data, setData] = useState(null);
  const [adding, setAdding] = useState(BLANK);
  const [editingId, setEditingId] = useState(null);
  const [draft, setDraft] = useState(BLANK);

  const load = useCallback(async () => {
    const d = await run(api.problemStatements);
    if (d) setData(d);
  }, [run]);
  useEffect(() => {
    load();
    const t = setInterval(load, REFRESH_MS);
    return () => clearInterval(t);
  }, [load]);

  /** Make a change, reload, and follow any WhatsApp send it started. Returns the result (undefined if it failed). */
  const act = async (fn, message) => {
    const out = await run(fn, message);
    await load();
    if (out?.job) follow(out.job);
    return out;
  };

  if (!data) return <div className="page"><p className="muted">Loading…</p></div>;
  const open = data.items.filter((p) => p.status === "open");
  const proposals = data.items.filter((p) => p.status === "proposed");
  const mode = data.mode;
  const askable = leadersChoose(mode) && data.teams_without > 0;

  const add = async (e) => {
    e.preventDefault();
    if (await act(() => api.createProblem(toBody(adding)), "Problem statement added.")) setAdding(BLANK);
  };
  const save = async (e) => {
    e.preventDefault();
    if (await act(() => api.editProblem(editingId, toBody(draft)), "Saved.")) setEditingId(null);
  };
  const remove = async (p) => {
    const onIt = p.teams ? ` ${plural(p.teams, "team")} will be left without one.` : "";
    if (await confirm({ title: `Delete “${p.title}”?`, message: `This can't be undone.${onIt}`, confirmLabel: "Delete", danger: true }))
      act(() => api.deleteProblem(p.id), "Deleted.");
  };
  const ask = async () => {
    if (await confirm({ title: "Ask team leaders now?", message: `The leaders of ${plural(data.teams_without, "team")} without a problem statement get the choice on WhatsApp.`, confirmLabel: "Send" }))
      follow(await run(api.askLeaders));
  };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h2>Problem statements</h2>
          <p className="muted small">
            {data.teams_total - data.teams_without} of {plural(data.teams_total, "team")} have one
            {proposals.length ? ` · ${proposals.length} waiting for your approval` : ""}
          </p>
        </div>
        <span className="spacer" />
        <button className="btn" onClick={() => go("teams")}>View teams</button>
        <button className="btn primary" onClick={ask} disabled={!askable || isRunning(job)}
          title={!leadersChoose(mode) ? "Organisers assign in this mode" : !data.teams_without ? "Every team has one" : undefined}>
          Ask leaders now
        </button>
      </div>
      {isRunning(job) && <JobProgress job={job} />}

      <section className="kpis">
        <Kpi icon="book" label="Problem statements" value={open.length} />
        <Kpi tone="green" icon="questions" label="Teams with one" value={data.teams_total - data.teams_without} />
        <Kpi tone="amber" icon="teams" label="Teams without" value={data.teams_without} />
        <Kpi tone="violet" icon="form" label="Awaiting approval" value={proposals.length} />
      </section>

      <section className="card">
        <h3>How teams get a problem statement</h3>
        <div className="mode-grid" role="radiogroup" aria-label="How teams get a problem statement">
          {PROBLEM_MODES.map((m) => (
            <label key={m.value} className={`mode-card ${mode === m.value ? "on" : ""}`}>
              <input type="radio" name="problem-mode" checked={mode === m.value}
                onChange={() => act(() => api.setProblemMode(m.value), `Teams now get a problem statement this way: ${m.title}.`)} />
              <b>{m.title}</b>
              <span className="muted small">{m.text}</span>
            </label>
          ))}
        </div>
      </section>

      {proposals.length > 0 && (
        <section className="card attention">
          <h3>Waiting for your approval <span className="badge warn">{proposals.length}</span></h3>
          <ul className="problem-list">{proposals.map((p) => <Proposal key={p.id} p={p} act={act} />)}</ul>
        </section>
      )}

      <section className="card">
        <h3>Your problem statements</h3>
        {!open.length && (
          <p className="muted empty">
            {mode === "propose" ? "Teams propose their own in this mode, so a list is optional." : "Add the first one below. Teams can pick or be given only what's listed here."}
          </p>
        )}
        <ul className="problem-list">
          {open.map((p) => (
            <li key={p.id}>
              {editingId === p.id ? (
                <ProblemForm value={draft} onChange={setDraft} onSubmit={save} onCancel={() => setEditingId(null)} submitLabel="Save" />
              ) : (
                <>
                  <div className="problem-text">
                    <b>{p.title}</b>{" "}
                    <span className={`badge ${p.max_teams && p.teams >= p.max_teams ? "warn" : ""}`}>
                      {p.max_teams ? `${p.teams}/${p.max_teams} teams` : plural(p.teams, "team")}
                    </span>
                    {p.proposed_by && <span className="muted small"> · proposed by {p.proposed_by}</span>}
                    {p.description && <div className="muted small"><WaText text={p.description} /></div>}
                    {p.team_names.length > 0 && <p className="muted small">Teams: {p.team_names.join(", ")}</p>}
                  </div>
                  <div className="actions">
                    <button className="btn small" onClick={() => { setEditingId(p.id); setDraft({ title: p.title, description: p.description, max_teams: p.max_teams ?? "" }); }}>Edit</button>
                    <button className="btn small danger" onClick={() => remove(p)}>Delete</button>
                  </div>
                </>
              )}
            </li>
          ))}
        </ul>
        <ProblemForm value={adding} onChange={setAdding} onSubmit={add} submitLabel="+ Add problem statement" />
      </section>
    </div>
  );
}
