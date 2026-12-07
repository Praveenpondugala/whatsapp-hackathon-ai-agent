import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import WaText from "./WaText.jsx";

// Test the RAG pipeline on its own: see what is retrieved, how each chunk scored,
// what the LLM received and what it answered. Nothing is saved.
export default function RagPlayground({ onError }) {
  const [turns, setTurns] = useState([]);
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState("");
  const [minScore, setMinScore] = useState("");
  const [generate, setGenerate] = useState(true);
  const [busy, setBusy] = useState(false);
  const endRef = useRef(null);

  // Block body on purpose: scrollIntoView() returns a Promise in current Chrome, and an effect may only
  // return a cleanup function (returning the Promise crashed the page with "n is not a function").
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [turns]);

  const ask = async (e) => {
    e.preventDefault();
    const q = query.trim();
    if (!q || busy) return;
    setQuery("");
    setBusy(true);
    const id = Date.now();
    setTurns((t) => [...t, { id, query: q }]);
    try {
      const opts = { generate };
      if (topK !== "") opts.top_k = Number(topK);
      if (minScore !== "") opts.min_score = Number(minScore);
      const result = await api.ragQuery(q, opts);
      setTurns((t) => t.map((x) => (x.id === id ? { ...x, result } : x)));
    } catch (err) {
      setTurns((t) => t.map((x) => (x.id === id ? { ...x, error: err.message } : x)));
      onError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card playground">
      <div className="modal-head">
        <h2>RAG playground</h2>
        {turns.length > 0 && (
          <button className="btn small" onClick={() => setTurns([])}>Clear</button>
        )}
      </div>
      <p className="muted small">
        Ask a question to see what the retriever finds: every top-K chunk with its similarity score, which ones pass
        the cutoff, the prompt sent to the LLM and its answer. Leave Top K or Min score empty to use the saved settings.
      </p>

      <div className="pg-log">
        {!turns.length && <p className="muted small empty">No queries yet.</p>}
        {turns.map((t) => (
          <Turn key={t.id} turn={t} />
        ))}
        <div ref={endRef} />
      </div>

      <form className="pg-input" onSubmit={ask}>
        <input
          className="pg-query"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Ask something your documents should answer…"
        />
        <div className="pg-options">
          <label>
            Top K
            <input type="number" min="1" max="20" placeholder="saved" value={topK} onChange={(e) => setTopK(e.target.value)} />
          </label>
          <label>
            Min score
            <input type="number" min="0" max="1" step="0.01" placeholder="saved" value={minScore} onChange={(e) => setMinScore(e.target.value)} />
          </label>
          <label className="check">
            <input type="checkbox" checked={generate} onChange={(e) => setGenerate(e.target.checked)} />
            Generate answer
          </label>
          <button className="btn primary" disabled={busy || !query.trim()}>{busy ? "Running…" : "Run"}</button>
        </div>
      </form>
    </section>
  );
}

function Turn({ turn }) {
  const { query, result, error } = turn;
  return (
    <div className="pg-turn">
      <div className="bubble user pg-q">{query}</div>
      {!result && !error && <div className="muted small">Running…</div>}
      {error && <div className="error">{error}</div>}
      {result && <Result r={result} />}
    </div>
  );
}

function Result({ r }) {
  const used = r.chunks.filter((c) => c.used).length;
  const t = r.timings;
  return (
    <div className="pg-result">
      {r.answer && (
        <div className="bubble assistant pg-answer">
          <div className="bubble-text"><WaText text={r.answer} /></div>
          <div className="bubble-meta">{r.answer.replace(/\*/g, "").length} chars</div>
          <div className="bubble-meta">
            via {r.provider}
            {r.sources.length > 0 && <> · 📄 {r.sources.join(", ")}</>}
          </div>
        </div>
      )}
      {r.note && <div className="callout small">{r.note}</div>}

      <div className="pg-meta small muted">
        <span>top_k <b>{r.params.top_k}</b></span>
        <span>min_score <b>{r.params.min_score}</b></span>
        <span><b>{used}</b>/{r.chunks.length} chunks used</span>
        {t.embed_ms != null && <span>embed {t.embed_ms} ms</span>}
        {t.search_ms != null && <span>search {t.search_ms} ms</span>}
        {t.llm_ms != null && <span>LLM {t.llm_ms} ms</span>}
        <span>total {t.total_ms} ms</span>
      </div>

      <div className="chunks">
        {r.chunks.map((c, i) => (
          <ChunkCard key={`${c.document_id}-${c.chunk_index}`} rank={i + 1} chunk={c} cutoff={r.params.min_score} />
        ))}
      </div>

      {r.prompt && (
        <details className="pg-prompt">
          <summary className="small">Prompt sent to the LLM</summary>
          <pre>{r.prompt}</pre>
        </details>
      )}
    </div>
  );
}

export function ChunkCard({ rank, chunk, cutoff }) {
  const [open, setOpen] = useState(false);
  const scored = cutoff != null;
  return (
    <div className={`chunk ${scored && !chunk.used ? "filtered" : ""}`}>
      <div className="chunk-head">
        {rank != null && <span className="chunk-rank">#{rank}</span>}
        <span className="chunk-doc">{chunk.document}</span>
        <span className="muted small">chunk {chunk.chunk_index}</span>
        <span className="muted small">{chunk.text.length} chars</span>
        {scored && (
          <>
            <span className="chunk-score mono">{chunk.score.toFixed(3)}</span>
            <span className={`badge ${chunk.used ? "ok" : "warn"}`}>{chunk.used ? "used" : "below cutoff"}</span>
          </>
        )}
      </div>
      {scored && (
        <div className="score-bar" title={`score ${chunk.score} · cutoff ${cutoff}`}>
          <div className="score-fill" style={{ width: `${Math.max(0, Math.min(1, chunk.score)) * 100}%` }} />
          <div className="score-cutoff" style={{ left: `${cutoff * 100}%` }} />
        </div>
      )}
      <div className={`chunk-text ${open ? "open" : ""}`} onClick={() => setOpen(!open)} title="Click to expand">
        {chunk.text}
      </div>
    </div>
  );
}
