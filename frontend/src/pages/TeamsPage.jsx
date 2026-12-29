import { useCallback, useEffect, useState } from "react";
import { api, AuthError } from "../api.js";
import { fmtDate } from "../store.js";
import { FEEDBACK_MAX, SCORE_MAX } from "../teams.js";
import { useConfirm, useJobFollower, useToast } from "../ui.jsx";
import DownloadButtons from "../components/DownloadButtons.jsx";
import JobProgress from "../components/JobProgress.jsx";
import WaTextarea from "../components/WaTextarea.jsx";
import { Avatar, Empty, Kpi } from "../components/ui-blocks.jsx";

const BLANK = { name: "", email: "", student_id: "", phone: "" };

/** Teams formed on WhatsApp after going live (leader = who created it; others joined with the code), plus any created here. */
export default function TeamsPage({ go, onLogout, role }) {
  const isAdmin = role === "admin";
  const toast = useToast();
  const [teams, setTeams] = useState([]);
  const [loading, setLoading] = useState(true);
  const [newName, setNewName] = useState("");
  const [search, setSearch] = useState("");
  const [allLocked, setAllLocked] = useState(false);
  const [problems, setProblems] = useState(null);
  const confirm = useConfirm();

  /** Make a change (fn), then reload. Returns fn's result (true if it has none), or false if it failed. */
  const run = useCallback(
    async (fn) => {
      try {
        const out = await fn();
        const [list, lock, problemList] = await Promise.all([api.teams(), api.lockAllStatus(), api.problemStatements()]);
        setTeams(list);
        setAllLocked(lock.locked);
        setProblems(problemList);
        return out ?? true;
      } catch (err) {
        if (err instanceof AuthError) onLogout?.();
        else toast.error(err.message);
        return false;
      } finally {
        setLoading(false);
      }
    },
    [onLogout, toast]
  );

  useEffect(() => {
    run(() => null);
    const t = setInterval(() => run(() => null), 15000);
    return () => clearInterval(t);
  }, [run]);

  const create = async (e) => {
    e.preventDefault();
    if (!newName.trim()) return;
    if (await run(() => api.createTeam(newName.trim()))) setNewName("");
  };

  const lockAll = async (locked) => {
    const ok = await confirm(
      locked
        ? { title: "Lock all teams?", message: "Only admins can change teams from now on. On WhatsApp nobody can create, join or leave a team, including teams you add later. You can still edit every team here.", confirmLabel: "Lock all teams" }
        : { title: "Unlock all teams?", message: "Every team is unlocked, including teams locked one by one. Participants can create, join and leave teams on WhatsApp again.", confirmLabel: "Unlock all" }
    );
    if (ok) run(() => api.lockAllTeams(locked));
  };

  const term = search.trim().toLowerCase();
  const shown = teams.filter(
    (t) =>
      !term ||
      [t.name, t.code, t.join_code, t.problem_statement?.title, ...[t.leader, ...t.members].filter(Boolean).flatMap((p) => [p.name, p.email, p.student_id, p.phone])].some((v) =>
        v?.toLowerCase().includes(term)
      )
  );
  const lockedCount = teams.filter((t) => t.locked).length;
  const size = (t) => t.members.length + (t.leader ? 1 : 0);
  const people = teams.reduce((n, t) => n + size(t), 0);

  return (
    <div className={`page${isAdmin ? "" : " judge"}`}>
      <div className="page-head">
        <h2>Teams</h2>
        <span className="muted small">
          {teams.length} team{teams.length === 1 ? "" : "s"} · {people} people{lockedCount ? ` · ${lockedCount} locked` : ""} · updates every 15s
        </span>
        <span className="spacer" />
        {allLocked && <span className="badge" title="Only admins can change teams">All teams locked</span>}
        {!allLocked && <button className="btn small" onClick={() => lockAll(true)}>Lock all</button>}
        {(allLocked || lockedCount > 0) && <button className="btn small" onClick={() => lockAll(false)}>Unlock all</button>}
        <DownloadButtons fetchFile={api.exportTeams} disabled={!teams.length} onLogout={onLogout} />
      </div>

      <section className="kpis">
        <Kpi icon="teams" label="Teams" value={teams.length} />
        <Kpi tone="violet" icon="users" label="People in teams" value={people} />
        <Kpi tone="green" icon="questions" label="Full teams" value={teams.filter((t) => size(t) >= t.max_members).length} />
        <Kpi tone="amber" icon="megaphone" label="Need members" value={teams.filter((t) => size(t) < t.min_members).length} />
      </section>

      <div className="card toolbar">
        <input className="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search team, join code, name, email, student ID…" />
        <form className="inline-form" onSubmit={create}>
          <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="New team name" />
          <button className="btn primary" disabled={!newName.trim()}>+ Add team</button>
        </form>
      </div>

      {loading && <p className="muted">Loading…</p>}
      {!loading && !teams.length && (
        <section className="card"><Empty icon="teams" title="No teams yet" text="Teams appear here when participants create them on WhatsApp after you go live." /></section>
      )}

      <div className="teams">
        {shown.map((t) => (
          <TeamCard key={t.id} team={t} run={run} allLocked={allLocked} problems={problems} go={go} isAdmin={isAdmin} />
        ))}
      </div>
    </div>
  );
}

function TeamCard({ team, run, allLocked, problems, go, isAdmin }) {
  const confirm = useConfirm();
  const toast = useToast();
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(team.name);
  const [editingId, setEditingId] = useState(null);
  const [draft, setDraft] = useState(BLANK);
  const [adding, setAdding] = useState(BLANK);
  const size = team.members.length + (team.leader ? 1 : 0);
  const sizeClass = size > team.max_members ? "err" : size >= team.min_members ? "ok" : "warn";

  const saveName = async (e) => {
    e.preventDefault();
    if (name.trim() && (await run(() => api.renameTeam(team.id, name.trim())))) setRenaming(false);
  };

  const saveEdit = async (e) => {
    e.preventDefault();
    if (!draft.name.trim()) return toast.error("Name is required.");
    if (await run(() => api.editMember(editingId, draft))) setEditingId(null);
  };

  const addMember = async (e) => {
    e.preventDefault();
    if (!adding.name.trim()) return toast.error("Name is required.");
    if (await run(() => api.addMember(team.id, adding))) setAdding(BLANK);
  };

  const removeUser = async (person, isLeader) => {
    const handover = isLeader ? " The next member who joined becomes the leader." : "";
    if (await confirm({ title: `Remove ${person.name} from ${team.name}?`, message: `They joined on WhatsApp, so they stay registered and can create or join another team. They and the team leader are told on WhatsApp.${handover}`, confirmLabel: "Remove", danger: true }))
      run(() => api.removeTeamUser(team.id, person.id));
  };

  const toggleLock = async () => {
    if (team.locked) return run(() => api.lockTeam(team.id, false));
    if (await confirm({ title: `Lock ${team.name}?`, message: "No one can join it with the join code, and its members can't leave it on WhatsApp. You can still edit it here, and unlock it at any time.", confirmLabel: "Lock team" }))
      run(() => api.lockTeam(team.id, true));
  };

  const removeTeam = async () => {
    if (await confirm({ title: `Delete ${team.name}?`, message: "Members who registered on WhatsApp stay registered and can create or join another team.", confirmLabel: "Delete team", danger: true }))
      run(() => api.deleteTeam(team.id));
  };

  return (
    <section className="card team" id={`team-${team.id}`}>
      <div className="team-head">
        <span className="team-code">{team.code}</span>
        {team.join_code && <span className="join-code" title="Join code">{team.join_code}</span>}
        {renaming ? (
          <form className="inline-form" onSubmit={saveName}>
            <input value={name} onChange={(e) => setName(e.target.value)} autoFocus />
            <button className="btn small primary">Save</button>
            <button type="button" className="btn small" onClick={() => { setName(team.name); setRenaming(false); }}>Cancel</button>
          </form>
        ) : (
          <>
            <h3 className="team-name">
              {team.name}{" "}
              <span className={`badge ${sizeClass}`} title={`Team size ${team.min_members}–${team.max_members}`}>
                {size}/{team.max_members} {size < team.min_members ? `· needs ${team.min_members - size} more` : ""}
              </span>
            </h3>
            <span className="muted small">Registered {fmtDate(team.created_at)}</span>
            {team.locked && <span className="badge" title="Members can't join or leave on WhatsApp">Locked</span>}
            <button className="btn small" onClick={() => setRenaming(true)}>Rename</button>
            <button className="btn small" onClick={toggleLock} disabled={allLocked} title={allLocked ? "All teams are locked. Use Unlock all." : undefined}>
              {team.locked ? "Unlock" : "Lock"}
            </button>
            <button className="btn small danger" onClick={removeTeam}>Delete team</button>
          </>
        )}
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Role</th>
              <th>Name</th>
              <th>Email</th>
              <th>Student ID</th>
              <th>Phone No</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {team.leader && (
              <tr>
                <td><span className="badge ok">Leader</span></td>
                <td><span className="person"><Avatar name={team.leader.name} />{team.leader.name}</span></td>
                <td>{team.leader.email || <span className="muted">—</span>}</td>
                <td className="mono">{team.leader.student_id || <span className="muted">—</span>}</td>
                <td className="mono">+{team.leader.phone}</td>
                <td className="actions">
                  <button className="btn small danger" onClick={() => removeUser(team.leader, true)}>Remove</button>
                </td>
              </tr>
            )}
            {!team.leader && !team.members.length && (
              <tr>
                <td colSpan={6} className="muted small">No members yet.</td>
              </tr>
            )}
            {team.members.map((m) =>
              m.kind === "user" ? (
                <tr key={`u${m.id}`}>
                  <td>Member</td>
                  <td><span className="person"><Avatar name={m.name} />{m.name}</span></td>
                  <td>{m.email || <span className="muted">—</span>}</td>
                  <td className="mono">{m.student_id || <span className="muted">—</span>}</td>
                  <td className="mono">+{m.phone}</td>
                  <td className="actions">
                    <button className="btn small danger" onClick={() => removeUser(m, false)}>Remove</button>
                  </td>
                </tr>
              ) : editingId === m.id ? (
                <tr key={m.id}>
                  <td colSpan={6}>
                    <form className="member-form" onSubmit={saveEdit}>
                      <MemberInputs value={draft} onChange={setDraft} />
                      <button className="btn small primary">Save</button>
                      <button type="button" className="btn small" onClick={() => setEditingId(null)}>Cancel</button>
                    </form>
                  </td>
                </tr>
              ) : (
                <tr key={m.id}>
                  <td>Member</td>
                  <td><span className="person"><Avatar name={m.name} />{m.name}</span></td>
                  <td>{m.email || <span className="muted">—</span>}</td>
                  <td className="mono">{m.student_id || <span className="muted">—</span>}</td>
                  <td className="mono">{m.phone || <span className="muted">—</span>}</td>
                  <td className="actions">
                    <button
                      className="btn small"
                      onClick={() => {
                        setEditingId(m.id);
                        setDraft({ name: m.name || "", email: m.email || "", student_id: m.student_id || "", phone: m.phone || "" });
                      }}
                    >
                      Edit
                    </button>
                    <button className="btn small danger" onClick={async () => (await confirm({ title: `Remove ${m.name}?`, message: `They will be removed from ${team.name}.`, confirmLabel: "Remove", danger: true })) && run(() => api.deleteMember(m.id))}>
                      Delete
                    </button>
                  </td>
                </tr>
              )
            )}
          </tbody>
        </table>
      </div>

      {isAdmin && (
        <details className="fold">
          <summary>Add teammate</summary>
          <form className="member-form add" onSubmit={addMember}>
            <MemberInputs value={adding} onChange={setAdding} />
            <button className="btn small primary">Add</button>
          </form>
        </details>
      )}

      {/* judges come here to give feedback, so it starts open for them */}
      <details className="fold" open={!isAdmin || undefined}>
        <summary>
          Problem statement and feedback
          <span className="muted small">
            {team.problem_statement?.title || "No problem statement"}
            {team.score != null ? ` · score ${team.score}` : ""}
          </span>
        </summary>
        <TeamReview team={team} problems={problems} run={run} go={go} isAdmin={isAdmin} />
      </details>
    </section>
  );
}

const SOURCE_LABEL = { admin: "Assigned by organisers", leader: "Chosen by the team leader" };

/** The team's problem statement: its status, and (admins) a picker. With none to pick, a link to add some. */
function ProblemField({ team, problems, assign, go, isAdmin, hasMembers }) {
  const current = team.problem_statement;
  const options = (problems?.items || []).filter((p) => p.status === "open" || p.id === current?.id);
  const status = !current ? <span className="badge">Not chosen yet</span>
    : current.status === "proposed" ? <span className="badge warn">Proposed · waiting for approval</span>
    : <span className="badge ok">{SOURCE_LABEL[team.problem_source] || "Set"}</span>;
  return (
    <div className="field">
      <span>Problem statement {status}</span>
      {!isAdmin ? <b>{current?.title || "—"}</b>
        : options.length ? (
          <>
            <select value={current?.id || ""} onChange={assign} aria-label="Problem statement">
              <option value="">Not chosen yet</option>
              {options.map((p) => <option key={p.id} value={p.id}>{p.title}{p.status === "proposed" ? " (proposed)" : ""}</option>)}
            </select>
            {hasMembers && <span className="muted small">Choosing one here tells the team on WhatsApp.</span>}
            {current?.status === "proposed" && <button type="button" className="link-btn small" onClick={() => go("problems")}>Review the proposal →</button>}
          </>
        ) : (
          <button type="button" className="btn small" onClick={() => go("problems")}>+ Add problem statements</button>
        )}
    </div>
  );
}

/** The team's problem statement and the organisers' feedback (sent to the team on WhatsApp when ready). */
function TeamReview({ team, problems, run, go, isAdmin }) {
  const confirm = useConfirm();
  const toast = useToast();
  // Unsaved edits survive the page's 15-second refresh: these start from the saved values only once.
  const [feedback, setFeedback] = useState(team.feedback || "");
  const [score, setScore] = useState(team.score ?? "");
  const { job, follow } = useJobFollower();
  const dirty = feedback.trim() !== (team.feedback || "") || String(score) !== String(team.score ?? "");
  const hasMembers = !!team.leader || team.members.some((m) => m.kind === "user");

  const assign = async (e) => {
    const id = e.target.value ? Number(e.target.value) : null;
    const r = await run(() => api.assignProblem(team.id, id));
    if (r?.job) await follow(r.job);
  };

  const save = async (e) => {
    e.preventDefault();
    const body = { feedback: feedback.trim() || null, score: score === "" ? null : Number(score) };
    if (await run(() => api.saveFeedback(team.id, body))) toast.success("Feedback saved.");
  };

  const send = async () => {
    const again = team.feedback_sent_at ? ` It was already sent on ${fmtDate(team.feedback_sent_at)}.` : "";
    if (await confirm({ title: `Send feedback to ${team.name}?`, message: `Every member registered on WhatsApp gets it.${again}`, confirmLabel: "Send" }))
      await follow(await run(() => api.sendFeedback(team.id)));
  };

  return (
    <div className="team-review">
      <ProblemField team={team} problems={problems} assign={assign} go={go} isAdmin={isAdmin} hasMembers={hasMembers} />
      <form className="team-feedback" onSubmit={save}>
        <div className="field">
          Feedback
          <WaTextarea value={feedback} onChange={setFeedback} maxLength={FEEDBACK_MAX} rows={3} aria-label="Feedback"
            placeholder="What went well, what to improve…" />
        </div>
        <label className="field score">
          Score (0–{SCORE_MAX})
          <input type="number" min={0} max={SCORE_MAX} step={1} value={score} onChange={(e) => setScore(e.target.value)} />
        </label>
        <div className="team-feedback-actions">
          <button className="btn small primary" disabled={!dirty}>Save feedback</button>
          <button type="button" className="btn small" onClick={send}
            disabled={dirty || !hasMembers || (!team.feedback && team.score == null)}
            title={dirty ? "Save first" : !hasMembers ? "Nobody in this team is registered on WhatsApp" : undefined}>
            Send to team on WhatsApp
          </button>
          {team.feedback_sent_at && <span className="muted small">Sent {fmtDate(team.feedback_sent_at)}</span>}
        </div>
      </form>
      <JobProgress job={job} />
    </div>
  );
}

function MemberInputs({ value, onChange }) {
  const set = (k) => (e) => onChange({ ...value, [k]: e.target.value });
  return (
    <>
      <input value={value.name} onChange={set("name")} placeholder="Name" />
      <input value={value.email} onChange={set("email")} placeholder="Email" type="email" />
      <input value={value.student_id} onChange={set("student_id")} placeholder="Student ID" />
      <input value={value.phone} onChange={set("phone")} placeholder="Phone (optional)" />
    </>
  );
}
