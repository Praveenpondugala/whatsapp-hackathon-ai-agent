import { useState } from "react";
import { api } from "../api.js";
import useCandidates from "../hooks/useCandidates.js";

const PICK_SIZE = 20; // matches listed at a time: search to find anyone else
import { useToast } from "../ui.jsx";
import { splitMulti } from "../answers.js";

/**
 * Record answers on a registered candidate's behalf (e.g. collected on paper or by phone). Saved on the server
 * with the candidate's WhatsApp answers, marked as entered by an admin; questions answered here are no longer
 * waiting for them on WhatsApp. Picking a candidate who already answered loads their answers for editing.
 */
export default function CandidateForm({ set, existing, onBack, onSaved }) {
  const toast = useToast();
  const [search, setSearch] = useState("");
  const { candidates, total, loading } = useCandidates({ search, pageSize: PICK_SIZE, poll: false });
  const [userId, setUserId] = useState("");
  const [picked, setPicked] = useState(null); // the chosen candidate, kept when a new search no longer lists them
  const [answers, setAnswers] = useState({});
  const [busy, setBusy] = useState(false);

  const choose = (id) => {
    setUserId(id);
    setPicked(candidates.find((c) => String(c.id) === id) || null);
    const prior = existing.filter((a) => String(a.user_id) === id);
    setAnswers(
      Object.fromEntries(
        prior.map((a) => {
          const q = set.questions.find((x) => x.id === a.question_id);
          return [a.question_id, q?.type === "multi" ? splitMulti(a.answer, q.options) : a.answer];
        })
      )
    );
  };
  const hasPrior = userId && existing.some((a) => String(a.user_id) === userId);

  const toggle = (qid, o) => {
    const cur = Array.isArray(answers[qid]) ? answers[qid] : [];
    setAnswers({ ...answers, [qid]: cur.includes(o) ? cur.filter((x) => x !== o) : [...cur, o] });
  };
  const filled = (v) => (Array.isArray(v) ? v.length > 0 : !!String(v ?? "").trim());

  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    if (!userId) return toast.error("Choose the candidate these answers are from.");
    const body = Object.fromEntries(
      set.questions.filter((q) => filled(answers[q.id])).map((q) => [q.id, Array.isArray(answers[q.id]) ? answers[q.id] : answers[q.id].trim()])
    );
    if (!Object.keys(body).length) return toast.error("Answer at least one question.");
    setBusy(true);
    try {
      const r = await api.addAdminAnswers(set.id, Number(userId), body);
      toast.success(`Saved ${r.saved} answer${r.saved === 1 ? "" : "s"}.`);
      onSaved();
    } catch (err) {
      toast.error(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page">
      <div className="page-head">
        <button className="btn small" onClick={onBack}>← Back</button>
        <h2>Record answers · {set.title || "Question set"}</h2>
      </div>

      <form className="card composer candidate-form" onSubmit={submit}>
        <p className="muted small">
          For answers collected outside WhatsApp. They are saved with the candidate's other answers and count for the leaderboard.
        </p>
        <label className="field">
          Candidate
          <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name, phone, email or student ID…" aria-label="Search candidates" />
          <select value={userId} onChange={(e) => choose(e.target.value)} disabled={loading && !candidates.length}>
            <option value="">{loading && !candidates.length ? "Loading candidates…" : "Choose a registered candidate…"}</option>
            {picked && !candidates.some((c) => c.id === picked.id) && <option value={picked.id}>{picked.name || "—"} ({picked.phone})</option>}
            {candidates.map((c) => (
              <option key={c.id} value={c.id}>{c.name || "—"} ({c.phone})</option>
            ))}
          </select>
          {total > candidates.length && <span className="hint">Showing {candidates.length} of {total}. Search to find someone else.</span>}
          {hasPrior && <span className="hint">This candidate has already answered: their answers are loaded, and saving replaces them.</span>}
        </label>

        {set.questions.map((q, i) => (
          <fieldset key={q.id} className="q-block">
            <legend className="q-text">{i + 1}. {q.text}</legend>
            {q.type === "poll" && (
              <div className="choices">
                {q.options.map((o) => (
                  <label key={o} className={`choice ${answers[q.id] === o ? "on" : ""}`}>
                    <input type="radio" name={q.id} checked={answers[q.id] === o} onChange={() => setAnswers({ ...answers, [q.id]: o })} />
                    {o}
                  </label>
                ))}
              </div>
            )}
            {q.type === "multi" && (
              <div className="choices">
                <span className="hint">Select all that apply</span>
                {q.options.map((o) => {
                  const on = Array.isArray(answers[q.id]) && answers[q.id].includes(o);
                  return (
                    <label key={o} className={`choice ${on ? "on" : ""}`}>
                      <input type="checkbox" checked={on} onChange={() => toggle(q.id, o)} />
                      {o}
                    </label>
                  );
                })}
              </div>
            )}
            {q.type === "text" && (
              <textarea
                rows={3}
                value={answers[q.id] || ""}
                onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })}
                placeholder="Type the answer…"
                maxLength={1000}
              />
            )}
          </fieldset>
        ))}

        <div className="composer-actions">
          <span className="muted small">Questions left blank are skipped.</span>
          <span className="spacer" />
          <button className="btn primary" disabled={busy}>{busy ? "Saving…" : "Save answers"}</button>
        </div>
      </form>
    </div>
  );
}
