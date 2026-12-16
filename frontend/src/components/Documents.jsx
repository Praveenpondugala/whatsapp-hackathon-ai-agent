import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { ChunkCard } from "./RagPlayground.jsx";
import { useConfirm } from "../ui.jsx";

const ACCEPT = ".pdf,.docx,.txt,.md,.csv";
const STATUS_CLASS = { ready: "ok", processing: "warn", failed: "err" };

const fmtSize = (b) =>
  b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(1)} MB`;
const fmtDate = (iso) => new Date(iso).toLocaleString();

const MAX_UPLOAD_MB = 20; // the backend limit (MAX_UPLOAD_MB); larger files are refused before sending

export default function Documents({ docs, onChanged, onError }) {
  const confirm = useConfirm();
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [viewing, setViewing] = useState(null);
  const inputRef = useRef(null);

  const upload = async (fileList) => {
    const files = [...fileList];
    if (!files.length || uploading) return;
    setUploading(true);
    // One request per file: the proxy caps a whole request at 25 MB, so several files sent together would be
    // refused even when each is within the 20 MB limit. Too-big files are skipped before anything is sent.
    const problems = [];
    try {
      for (const f of files) {
        if (f.size > MAX_UPLOAD_MB * 1024 * 1024) {
          problems.push(`${f.name}: larger than ${MAX_UPLOAD_MB} MB`);
          continue;
        }
        try {
          await api.uploadDocuments([f]);
          onChanged();
        } catch (err) {
          if (err?.name === "AuthError") throw err;
          problems.push(`${f.name}: ${err.message}`);
        }
      }
      if (problems.length) onError(new Error(problems.join("\n")));
    } catch (err) {
      onError(err);
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const remove = async (doc) => {
    if (!(await confirm({ title: "Delete document?", message: `"${doc.filename}" will no longer be used to answer questions.`, confirmLabel: "Delete", danger: true }))) return;
    try {
      await api.deleteDocument(doc.id);
      onChanged();
    } catch (err) {
      onError(err);
    }
  };

  return (
    <section className="card">
      <label
        className={`dropzone ${dragging ? "drag" : ""} ${uploading ? "busy" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          upload(e.dataTransfer.files);
        }}
      >
        <input ref={inputRef} type="file" multiple accept={ACCEPT} hidden onChange={(e) => upload(e.target.files)} />
        <strong>{uploading ? "Uploading…" : "Drop files here or click to upload"}</strong>
        <span className="muted small">PDF, DOCX, TXT, MD or CSV, up to 20 MB each. The WhatsApp bot answers questions from these.</span>
      </label>

      {!docs.length ? (
        <p className="muted empty">No documents yet.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Document</th>
                <th>Size</th>
                <th>Status</th>
                <th>Chunks</th>
                <th>Uploaded</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id}>
                  <td className="doc-name">{d.filename}</td>
                  <td className="small">{fmtSize(d.size_bytes)}</td>
                  <td>
                    <span className={`badge ${STATUS_CLASS[d.status] || ""}`}>
                      {d.status === "processing" ? "Indexing…" : d.status === "ready" ? "Ready" : "Failed"}
                    </span>
                    {d.outdated && (
                      <span
                        className="badge warn"
                        style={{ marginLeft: 4 }}
                        title={`Indexed with chunk size ${d.chunk_size ?? "?"} / overlap ${d.chunk_overlap ?? "?"}`}
                      >
                        Outdated
                      </span>
                    )}
                    {d.error && <div className="small err-text">{d.error}</div>}
                  </td>
                  <td>
                    {d.status === "ready" ? d.chunk_count : "—"}
                    {d.status === "ready" && (
                      <div className="muted small" title={d.can_reindex ? "chunk size / overlap" : "Uploaded before re-indexing was supported. Upload it again to make it re-indexable."}>
                        {d.chunk_size != null ? `${d.chunk_size}/${d.chunk_overlap}` : "legacy"}
                      </div>
                    )}
                  </td>
                  <td className="small">{fmtDate(d.created_at)}</td>
                  <td className="actions">
                    {d.status === "ready" && (
                      <button className="btn small" onClick={() => setViewing(d)}>Chunks</button>
                    )}
                    <button className="btn small danger" onClick={() => remove(d)}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {viewing && <ChunksModal doc={viewing} onClose={() => setViewing(null)} onError={onError} />}
    </section>
  );
}

function ChunksModal({ doc, onClose, onError }) {
  const [chunks, setChunks] = useState(null);

  useEffect(() => {
    api.documentChunks(doc.id).then(setChunks).catch(onError);
  }, [doc.id, onError]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="card modal wide" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h2>{doc.filename}</h2>
          <button className="btn small" onClick={onClose}>Close</button>
        </div>
        <p className="muted small">
          {doc.chunk_count} chunks · chunk size {doc.chunk_size ?? "?"} · overlap {doc.chunk_overlap ?? "?"}. Click a chunk to expand it.
        </p>
        <div className="chunks scroll">
          {chunks === null && <p className="muted">Loading…</p>}
          {chunks?.map((c) => (
            <ChunkCard key={c.chunk_index} chunk={c} />
          ))}
        </div>
      </div>
    </div>
  );
}
