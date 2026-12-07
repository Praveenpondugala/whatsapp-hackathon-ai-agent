import { useEffect, useState } from "react";
import { api } from "../api.js";

const FIELDS = [
  {
    key: "rag_top_k", label: "Top K", step: 1, min: 1, max: 20,
    help: "How many of the most similar chunks are retrieved for each question.",
  },
  {
    key: "rag_min_score", label: "Min score", step: 0.01, min: 0, max: 1,
    help: "Chunks below this cosine similarity are not given to the LLM. Higher means stricter: fewer but more relevant excerpts.",
  },
  {
    key: "rag_rules_min_score", label: "Fallback min score", step: 0.01, min: 0, max: 1,
    help: "When no LLM is available, the bot replies with the best chunk only if it scores at least this.",
  },
  {
    key: "answer_max_chars", label: "Max answer length (chars)", step: 10, min: 80, max: 1500,
    help: "Longest answer the bot sends on WhatsApp. Key facts are highlighted in bold. Longer answers are trimmed at a sentence.",
  },
  {
    key: "chunk_size", label: "Chunk size (chars)", step: 50, min: 100, max: 2000, indexing: true,
    help: "Maximum characters per chunk. Smaller chunks match more precisely; larger ones carry more context.",
  },
  {
    key: "chunk_overlap", label: "Chunk overlap (chars)", step: 10, min: 0, max: 500, indexing: true,
    help: "Text repeated between neighbouring chunks, so facts that span a boundary aren't lost.",
  },
];

export default function RagSettings({ onChanged, onError, refreshKey }) {
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  const apply = (d) => {
    setData(d);
    setForm(d.values);
  };

  useEffect(() => {
    api.ragSettings().then(apply).catch(onError);
  }, [onError, refreshKey]);

  if (!form) return <section className="card"><p className="muted">Loading settings…</p></section>;

  const dirty = FIELDS.some((f) => Number(form[f.key]) !== data.values[f.key]);
  const atDefaults = FIELDS.every((f) => data.values[f.key] === data.defaults[f.key]);

  const run = async (fn, okMessage) => {
    setSaving(true);
    setMessage("");
    try {
      apply(await fn());
      setMessage(okMessage);
      onChanged();
    } catch (err) {
      onError(err);
    } finally {
      setSaving(false);
    }
  };

  const save = (e) => {
    e.preventDefault();
    const values = Object.fromEntries(FIELDS.map((f) => [f.key, Number(form[f.key])]));
    run(() => api.saveRagSettings(values), "Saved. Retrieval uses the new values immediately.");
  };

  const reindex = async () => {
    setSaving(true);
    try {
      const r = await api.reindex(true);
      setMessage(
        `Re-indexing ${r.queued} document${r.queued === 1 ? "" : "s"}…` +
          (r.skipped_no_text ? ` ${r.skipped_no_text} older upload(s) must be uploaded again.` : "")
      );
      onChanged();
      apply(await api.ragSettings());
    } catch (err) {
      onError(err);
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="card">
      <div className="modal-head">
        <h2>RAG settings</h2>
        <span className="muted small">
          Embeddings: <span className="mono">{data.embedding_model}</span> · {data.embedding_dim} dims
        </span>
      </div>

      <form className="settings-grid" onSubmit={save}>
        {FIELDS.map((f) => (
          <label key={f.key} className="setting">
            <span className="setting-label">
              {f.label}
              {f.indexing && <span className="tag">indexing</span>}
            </span>
            <input
              type="number"
              step={f.step}
              min={f.min}
              max={f.max}
              value={form[f.key]}
              onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
            />
            <span className="muted small">
              {f.help} Default: {data.defaults[f.key]}.
            </span>
          </label>
        ))}

        <div className="settings-actions">
          <button className="btn primary" disabled={!dirty || saving}>Save</button>
          <button type="button" className="btn" disabled={!dirty || saving} onClick={() => setForm(data.values)}>
            Discard
          </button>
          <button
            type="button"
            className="btn"
            disabled={atDefaults || saving}
            onClick={() => run(api.resetRagSettings, "Reset to defaults.")}
          >
            Reset to defaults
          </button>
          {message && <span className="muted small">{message}</span>}
        </div>
      </form>

      {data.outdated_documents > 0 && (
        <div className="callout">
          <span>
            {data.outdated_documents} document{data.outdated_documents === 1 ? " was" : "s were"} indexed with
            different chunk settings. Re-index to apply the current ones.
          </span>
          <button className="btn small" onClick={reindex} disabled={saving}>Re-index now</button>
        </div>
      )}
    </section>
  );
}
