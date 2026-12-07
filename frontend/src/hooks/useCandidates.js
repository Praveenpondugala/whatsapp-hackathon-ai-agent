import { useCallback, useEffect, useState } from "react";
import { api, AuthError } from "../api.js";

const REFRESH_MS = 10000;
export const USERS_PAGE_DEFAULT = 50; // mirrors backend schemas.USERS_PAGE_DEFAULT
export const USERS_PAGE_MAX = 200; // mirrors backend schemas.USERS_PAGE_MAX

/** A participant from the API, shaped for the dashboard. */
export const toCandidate = (u) => ({
  id: u.id,
  name: u.name || "",
  phone: "+" + u.phone.replace(/^\+/, ""),
  email: u.email || "",
  studentId: u.student_id || "",
  teamName: u.team_name || "",
  isLeader: u.is_leader,
  extra: u.extra || {},
  registered: u.is_registered,
  registeredAt: u.registered_at || u.created_at,
});

/**
 * One page of candidates from the backend, searched on the server. Polls (when `poll`) so new registrations
 * appear without a reload. Returns { candidates, total, loading, error, reload }.
 */
export default function useCandidates({ status = "registered", search = "", page = 0, pageSize = USERS_PAGE_DEFAULT, poll = true, onAuthError } = {}) {
  const [rows, setRows] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const reload = useCallback(async () => {
    try {
      const r = await api.users({ status, search: search.trim(), limit: pageSize, offset: page * pageSize });
      setRows(r.items.map(toCandidate));
      setTotal(r.total);
      setError("");
    } catch (err) {
      if (err instanceof AuthError) onAuthError?.();
      else setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [status, search, page, pageSize, onAuthError]);

  useEffect(() => {
    setLoading(true);
    const t = setTimeout(reload, 250); // debounce search typing
    const i = poll ? setInterval(reload, REFRESH_MS) : null;
    return () => {
      clearTimeout(t);
      if (i) clearInterval(i);
    };
  }, [reload, poll]);

  return { candidates: rows, total, loading, error, reload };
}
