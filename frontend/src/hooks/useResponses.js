import { useCallback, useEffect, useState } from "react";
import { api, AuthError } from "../api.js";

/** WhatsApp poll answers saved by the backend. Refreshes every 15 s so new answers show up. */
export default function useResponses({ setId = "", onAuthError } = {}) {
  const [answers, setAnswers] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    try {
      setAnswers(await api.responses(setId));
      setError("");
    } catch (e) {
      if (e instanceof AuthError) onAuthError?.();
      else setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [setId, onAuthError]);

  useEffect(() => {
    reload();
    const t = setInterval(reload, 15000);
    return () => clearInterval(t);
  }, [reload]);

  return { answers, error, loading, reload };
}

/** { [setId]: { respondents, perQuestion: { [questionId]: count } } } */
export function countAnswers(answers) {
  const out = {};
  for (const a of answers) {
    const s = (out[a.set_id] ||= { users: new Set(), perQuestion: {} });
    s.users.add(a.user_id);
    s.perQuestion[a.question_id] = (s.perQuestion[a.question_id] || 0) + 1;
  }
  for (const s of Object.values(out)) s.respondents = s.users.size;
  return out;
}

/** Group answers for one set into one row per candidate: { id, name, email, phone, answers: {qid: answer}, at } */
export function groupByCandidate(answers) {
  const rows = new Map();
  for (const a of answers) {
    const r = rows.get(a.user_id) || {
      id: a.user_id,
      name: a.name || "—",
      email: a.email,
      phone: a.phone,
      answers: {},
      at: a.answered_at,
      byAdmin: false,
    };
    r.answers[a.question_id] = a.answer;
    if (a.source === "admin") r.byAdmin = true;
    if (a.answered_at > r.at) r.at = a.answered_at;
    rows.set(a.user_id, r);
  }
  return [...rows.values()];
}
