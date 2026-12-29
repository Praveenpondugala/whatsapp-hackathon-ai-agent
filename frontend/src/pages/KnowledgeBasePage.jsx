import { useCallback, useEffect, useState } from "react";
import { api, AuthError } from "../api.js";
import Documents from "../components/Documents.jsx";
import RagSettings from "../components/RagSettings.jsx";
import RagPlayground from "../components/RagPlayground.jsx";
import { Kpi } from "../components/ui-blocks.jsx";

/** Documents the bot answers questions from, retrieval settings and a playground to try questions. */
export default function KnowledgeBasePage({ onLogout }) {
  const [docs, setDocs] = useState([]);
  const [error, setError] = useState("");

  const onError = useCallback((err) => (err instanceof AuthError ? onLogout?.() : setError(err.message)), [onLogout]);

  const load = useCallback(async () => {
    try {
      setDocs(await api.documents());
      setError("");
    } catch (err) {
      onError(err);
    }
  }, [onError]);

  const indexing = docs.some((d) => d.status === "processing");
  const docsKey = docs.map((d) => `${d.id}:${d.status}:${d.outdated}`).join(",");

  useEffect(() => {
    load();
    const t = setInterval(load, indexing ? 3000 : 15000);
    return () => clearInterval(t);
  }, [load, indexing]);

  return (
    <div className="page">
      <div className="page-head">
        <h2>Knowledge base</h2>
        <span className="muted small">
          The WhatsApp bot answers participants' questions from these documents, before, during and after registration.
        </span>
      </div>
      {error && <div className="error">{error}</div>}
      <section className="kpis three">
        <Kpi icon="book" label="Documents" value={docs.length} />
        <Kpi tone="green" icon="questions" label="Ready to answer from" value={docs.filter((d) => d.status === "ready").length} />
        <Kpi tone="violet" icon="form" label="Passages indexed" value={docs.reduce((n, d) => n + (d.chunk_count || 0), 0)} />
      </section>
      <div className="stack">
        <Documents docs={docs} onChanged={load} onError={onError} />
        <details className="fold fold-page">
          <summary>Advanced: search settings and playground</summary>
          <div className="stack">
            <RagSettings onChanged={load} onError={onError} refreshKey={docsKey} />
            <RagPlayground onError={onError} />
          </div>
        </details>
      </div>
    </div>
  );
}
