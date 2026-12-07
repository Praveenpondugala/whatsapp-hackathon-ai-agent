import { useCallback, useEffect, useState } from "react";
import { api, AuthError } from "../api.js";

const REFRESH_MS = 15000;
const LEGACY_KEY = "hackathon:questionSets"; // drafts were kept in this browser before the server library
const BACKUP_KEY = "hackathon:questionSets:imported";

let importing = null; // one import per page load, however many components use the hook

/**
 * Moves drafts saved in this browser by an older version to the server, once. Sent sets are already on the
 * server (sending stored them). The old data is kept under BACKUP_KEY rather than deleted.
 * Returns how many drafts couldn't be imported (invalid questions).
 */
function importLocalDrafts() {
  if (importing) return importing;
  importing = (async () => {
    let raw;
    try {
      raw = localStorage.getItem(LEGACY_KEY);
    } catch {
      return 0;
    }
    if (!raw) return 0;
    let sets = [];
    try {
      sets = JSON.parse(raw);
    } catch {
      /* unreadable: nothing to import */
    }
    let failed = 0;
    for (const s of Array.isArray(sets) ? sets : []) {
      if (!s?.id || s.status === "sent" || !Array.isArray(s.questions) || !s.questions.length) continue;
      try {
        await api.createQuestionSet({ id: String(s.id), title: s.title || "", questions: s.questions });
      } catch (e) {
        if (e instanceof AuthError) throw e; // try again after signing in
        failed += 1;
      }
    }
    try {
      localStorage.setItem(BACKUP_KEY, raw);
      localStorage.removeItem(LEGACY_KEY);
    } catch {
      /* ignore */
    }
    return failed;
  })().catch((e) => {
    importing = null;
    throw e;
  });
  return importing;
}

/** The question set library from the server: { sets, loading, error, reload, importFailed }. */
export default function useQuestionSets({ onAuthError } = {}) {
  const [sets, setSets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [importFailed, setImportFailed] = useState(0);

  const reload = useCallback(async () => {
    try {
      setImportFailed(await importLocalDrafts());
      setSets(await api.questionSets());
      setError("");
    } catch (e) {
      if (e instanceof AuthError) onAuthError?.();
      else setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [onAuthError]);

  useEffect(() => {
    reload();
    const t = setInterval(reload, REFRESH_MS);
    return () => clearInterval(t);
  }, [reload]);

  return { sets, loading, error, reload, importFailed };
}
