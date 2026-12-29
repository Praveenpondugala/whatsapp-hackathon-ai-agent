import { useMemo, useState } from "react";
import { fmtDate } from "../store.js";
import useResponses, { groupByCandidate } from "../hooks/useResponses.js";
import useQuestionSets from "../hooks/useQuestionSets.js";
import { splitMulti } from "../answers.js";
import { downloadCsv } from "../csv.js";
import { Kpi } from "../components/ui-blocks.jsx";

/**
 * Every answer to the Questions-page questions, one table per question set: one row per candidate and one
 * column per question, so a candidate's answers read across. Filter by set, search, and export to CSV.
 */
export default function ResponsesPage({ onLogout }) {
  const { answers, error, loading, reload } = useResponses({ onAuthError: onLogout });
  const { sets } = useQuestionSets({ onAuthError: onLogout });
  const [setFilter, setSetFilter] = useState("");
  const [search, setSearch] = useState("");

  // Sets with answers, newest first. A set deleted since keeps its answers' titles and question texts.
  const groups = useMemo(() => {
    const bySet = new Map();
    for (const a of answers) (bySet.get(a.set_id) || bySet.set(a.set_id, []).get(a.set_id)).push(a);
    const known = new Map(sets.map((s) => [s.id, s]));
    const out = [...bySet.entries()].map(([id, rows]) => {
      const s = known.get(id);
      const questions = s
        ? s.questions
        : [...new Map(rows.map((a) => [a.question_id, { id: a.question_id, text: a.question_text, type: a.question_type, options: [] }])).values()];
      return { id, title: s?.title || rows[0]?.set_title || "Untitled set", sentAt: s?.sent_at, questions, rows };
    });
    return out.sort((x, y) => String(y.sentAt || "").localeCompare(String(x.sentAt || "")));
  }, [answers, sets]);

  const term = search.trim().toLowerCase();
  const shown = groups
    .filter((g) => !setFilter || g.id === setFilter)
    .map((g) => ({
      ...g,
      people: groupByCandidate(g.rows).filter(
        (p) => !term || [p.name, p.email, p.phone, ...Object.values(p.answers)].some((v) => String(v || "").toLowerCase().includes(term))
      ),
    }));
  const people = new Set(answers.map((a) => a.user_id)).size;

  const exportCsv = () => {
    const rows = [];
    for (const g of shown) {
      rows.push(["Question set", "Name", "Phone", "Email", ...g.questions.map((q, i) => `Q${i + 1}. ${q.text}`), "Answered", "Last answer", "Entered by admin"]);
      for (const p of g.people)
        rows.push([
          g.title, p.name, p.phone, p.email,
          ...g.questions.map((q) => p.answers[q.id]),
          `${g.questions.filter((q) => p.answers[q.id]).length}/${g.questions.length}`,
          p.at ? new Date(p.at).toLocaleString() : "", p.byAdmin ? "yes" : "",
        ]);
      rows.push([]);
    }
    downloadCsv(`responses-${new Date().toISOString().slice(0, 10)}.csv`, rows);
  };

  return (
    <div className="page">
      <div className="page-head">
        <h2>Responses</h2>
        <span className="muted small">
          {answers.length} answer{answers.length === 1 ? "" : "s"} from {people} candidate{people === 1 ? "" : "s"} · updates every 15s
        </span>
        <span className="spacer" />
        <button className="btn small" onClick={exportCsv} disabled={!shown.some((g) => g.people.length)}>Export CSV</button>
        <button className="btn small" onClick={reload}>Refresh</button>
      </div>

      <section className="kpis three">
        <Kpi icon="chat" label="Answers" value={answers.length} />
        <Kpi tone="violet" icon="users" label="People who answered" value={people} />
        <Kpi tone="green" icon="questions" label="Question sets answered" value={groups.length} />
      </section>

      <section className="card toolbar-card">
        <div className="add-row">
          <select value={setFilter} onChange={(e) => setSetFilter(e.target.value)} aria-label="Question set">
            <option value="">All question sets ({groups.length})</option>
            {groups.map((g) => <option key={g.id} value={g.id}>{g.title}</option>)}
          </select>
          <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, email, phone or answer" aria-label="Search responses" />
        </div>
        {error && <p className="error">{error}</p>}
      </section>

      {loading ? (
        <section className="card"><p className="muted small">Loading…</p></section>
      ) : !groups.length ? (
        <section className="card empty-state">
          <p><strong>No answers yet</strong></p>
          <p className="muted small">Answers appear here as soon as candidates reply on WhatsApp to a question set you sent.</p>
        </section>
      ) : (
        shown.map((g) => (
          <section key={g.id} className="card">
            <div className="row-between resp-head">
              <h3>{g.title}</h3>
              <span className="muted small">
                {g.sentAt ? `Sent ${fmtDate(g.sentAt)} · ` : ""}{g.people.length} candidate{g.people.length === 1 ? "" : "s"}{term ? " match" : " responded"}
              </span>
            </div>
            {!g.people.length ? (
              <p className="muted small">No candidates match your search.</p>
            ) : (
              <div className="table-wrap">
                <table className="resp-table">
                  <thead>
                    <tr>
                      <th>Candidate</th>
                      {g.questions.map((q, i) => (
                        <th key={q.id} title={q.text}>
                          <span className="resp-q-num">Q{i + 1}</span>
                          <span className="resp-q-text">{q.text}</span>
                        </th>
                      ))}
                      <th>Answered</th>
                      <th>Last answer</th>
                    </tr>
                  </thead>
                  <tbody>
                    {g.people.map((p) => {
                      const done = g.questions.filter((q) => p.answers[q.id]).length;
                      return (
                        <tr key={p.id}>
                          <td className="resp-who">
                            <strong>{p.name}</strong>
                            {p.byAdmin && <span className="badge source-admin" title="Some answers were entered by an admin">admin</span>}
                            <span className="muted small mono">{p.phone ? `+${String(p.phone).replace(/^\+/, "")}` : ""}</span>
                            {p.email && <span className="muted small">{p.email}</span>}
                          </td>
                          {g.questions.map((q) => (
                            <td key={q.id} className="answer-cell">
                              <Answer question={q} value={p.answers[q.id]} />
                            </td>
                          ))}
                          <td>
                            <span className={`badge ${done === g.questions.length ? "ok" : "warn"}`}>{done}/{g.questions.length}</span>
                          </td>
                          <td className="small">{fmtDate(p.at)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        ))
      )}
    </div>
  );
}

function Answer({ question, value }) {
  if (!value) return <span className="muted">—</span>;
  if (question.type === "multi" && question.options?.length) {
    const picked = splitMulti(value, question.options);
    if (picked.length) return <span className="chips">{picked.map((o) => <span key={o} className="chip">{o}</span>)}</span>;
  }
  return <strong>{value}</strong>;
}
