import { fmtDate } from "../store.js";
import { useConfirm } from "../ui.jsx";
import { hasOptions, picks } from "../answers.js";

/** Answers collected for one question set: option tallies plus every candidate's full response. */
export default function ResponsesView({ set, responses, onBack, onRecord, onDelete }) {
  const confirm = useConfirm();

  return (
    <div className="page">
      <div className="page-head">
        <button className="btn small" onClick={onBack}>← Back</button>
        <h2>{set.title || "Responses"}</h2>
        <span className="muted small">{responses.length} candidate{responses.length === 1 ? "" : "s"} responded</span>
        <span className="spacer" />
        <button className="btn" onClick={onRecord}>Record answers</button>
      </div>

      {set.questions.map((q, i) => (
        <section key={q.id} className="card">
          <h3>{i + 1}. {q.text}</h3>
          {hasOptions(q) ? <OptionTally question={q} responses={responses} /> : <TextAnswers question={q} responses={responses} />}
        </section>
      ))}

      <section className="card">
        <h3>All responses</h3>
        {!responses.length ? (
          <p className="muted small">No responses yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Phone No</th>
                  {set.questions.map((q, i) => <th key={q.id} title={q.text}>Q{i + 1}</th>)}
                  <th>Received</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {responses.map((r) => (
                  <tr key={r.id}>
                    <td>
                      {r.name}
                      {r.byAdmin && <span className="badge source-admin" title="Some answers were entered by an admin">admin</span>}
                    </td>
                    <td>{r.email || <span className="muted">—</span>}</td>
                    <td className="mono">{r.phone || <span className="muted">—</span>}</td>
                    {set.questions.map((q) => <td key={q.id} className="answer-cell">{r.answers[q.id] || <span className="muted">—</span>}</td>)}
                    <td className="small">{fmtDate(r.at)}</td>
                    <td className="actions">
                      <button
                        className="btn small danger"
                        onClick={async () =>
                          (await confirm({
                            title: "Delete response?",
                            message: `${r.name}'s answers to this set will be deleted.`,
                            confirmLabel: "Delete",
                            danger: true,
                          })) && onDelete(r)
                        }
                      >
                        Delete
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

function OptionTally({ question, responses }) {
  const answered = responses.filter((r) => r.answers[question.id]);
  const counts = question.options.map((o) => answered.filter((r) => picks(question, r.answers[question.id], o)).length);
  // A single choice adds up to 100%; with multiple answers each option is a share of the people who answered.
  const base = answered.length;
  return (
    <div className="tally">
      {question.type === "multi" && (
        <p className="muted small">Multiple answers: {base} answered, each could pick several options.</p>
      )}
      {question.options.map((o, i) => {
        const pct = base ? Math.round((counts[i] / base) * 100) : 0;
        const correct = (question.correct || []).includes(o);
        return (
          <div key={o} className="tally-row">
            <div className="tally-label">
              <span>{o}{correct && <span className="badge ok" title="Marked correct">correct</span>}</span>
              <span className="muted small">{counts[i]} · {pct}%</span>
            </div>
            <div className="bar"><div className="bar-fill" style={{ width: `${pct}%` }} /></div>
          </div>
        );
      })}
    </div>
  );
}

function TextAnswers({ question, responses }) {
  const answered = responses.filter((r) => r.answers[question.id]);
  if (!answered.length) return <p className="muted small">No answers yet.</p>;
  return (
    <ul className="text-answers">
      {answered.map((r) => (
        <li key={r.id}>
          <p className="answer-text">{r.answers[question.id]}</p>
          <p className="muted small">— {r.name}{r.phone ? ` · ${r.phone}` : ""} · {fmtDate(r.at)}</p>
        </li>
      ))}
    </ul>
  );
}
