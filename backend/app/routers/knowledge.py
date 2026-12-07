"""Knowledge base: document upload / indexing, retrieval settings and the RAG playground."""

from pathlib import Path
from time import perf_counter

from fastapi import BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import agent, app_settings, llm, rag
from ..config import get_settings
from ..db import Document, DocumentChunk, get_db
from ..schemas import ChunkOut, DocumentOut, RagQueryIn, RagQueryOut, RagSettings, RagSettingsOut
from . import admin_router

router = admin_router("knowledge base")


def _doc_out(doc: Document, params: dict) -> DocumentOut:
    out = DocumentOut.model_validate(doc)
    out.outdated = rag.is_outdated(doc, params)
    out.can_reindex = bool(doc.content)
    return out


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)):
    params = rag.get_params(db)
    return [_doc_out(d, params) for d in db.scalars(select(Document).order_by(Document.created_at.desc()))]


@router.post("/documents", response_model=list[DocumentOut], status_code=201)
def upload_documents(background: BackgroundTasks, files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    """Files are checked first, saved, then extracted / chunked / embedded in the background."""
    s = get_settings()
    if len(files) > s.max_upload_files:
        raise HTTPException(400, f"Upload at most {s.max_upload_files} files at a time")
    max_bytes = s.max_upload_mb * 1024 * 1024
    accepted: list[tuple[str, str | None, bytes]] = []
    for f in files:  # validate everything before saving anything
        name = Path(f.filename or "").name
        if Path(name).suffix.lower() not in rag.SUPPORTED_EXTENSIONS:
            raise HTTPException(400, f"{name or 'File'}: unsupported type. Use {', '.join(sorted(rag.SUPPORTED_EXTENSIONS))}")
        data = f.file.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise HTTPException(413, f"{name}: larger than {s.max_upload_mb} MB")
        if not data:
            raise HTTPException(400, f"{name}: file is empty")
        accepted.append((name, f.content_type, data))

    docs = []
    for name, content_type, data in accepted:
        doc = Document(filename=name, content_type=content_type, size_bytes=len(data))
        db.add(doc)
        db.commit()
        background.add_task(rag.ingest_document, doc.id, doc.filename, data)
        docs.append(doc)
    params = rag.get_params(db)
    return [_doc_out(d, params) for d in docs]


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc_id))
    db.delete(doc)
    db.commit()


@router.get("/documents/{doc_id}/chunks", response_model=list[ChunkOut])
def document_chunks(doc_id: int, db: Session = Depends(get_db)):
    """All chunks of one document, in order: shows exactly how the text was split."""
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    rows = db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id).order_by(DocumentChunk.chunk_index))
    return [ChunkOut(document=doc.filename, document_id=doc.id, chunk_index=c.chunk_index, text=c.text, score=0) for c in rows]


@router.post("/documents/reindex")
def reindex_documents(background: BackgroundTasks, only_outdated: bool = True, db: Session = Depends(get_db)):
    """Re-chunk and re-embed documents with the current chunk settings."""
    params = rag.get_params(db)
    docs = db.scalars(select(Document).where(Document.status.in_(("ready", "failed")))).all()
    targets = [d for d in docs if d.content and (not only_outdated or rag.is_outdated(d, params) or d.status == "failed")]
    for d in targets:
        d.status, d.error = "processing", None
    db.commit()
    background.add_task(rag.reindex_documents, [d.id for d in targets])
    return {"queued": len(targets), "skipped_no_text": sum(1 for d in docs if not d.content)}


# ---------- settings + playground ----------

def _rag_settings_out(db: Session) -> RagSettingsOut:
    s = get_settings()
    params = rag.get_params(db)
    docs = db.scalars(select(Document).where(Document.status == "ready")).all()
    return RagSettingsOut(
        values=RagSettings(**params),
        defaults=RagSettings(**rag.default_params()),
        embedding_model=s.embedding_model,
        embedding_dim=s.embedding_dim,
        outdated_documents=sum(rag.is_outdated(d, params) for d in docs),
    )


@router.get("/rag/settings", response_model=RagSettingsOut)
def get_rag_settings(db: Session = Depends(get_db)):
    return _rag_settings_out(db)


@router.put("/rag/settings", response_model=RagSettingsOut)
def update_rag_settings(body: RagSettings, db: Session = Depends(get_db)):
    """Takes effect immediately for retrieval. Chunk settings apply to new uploads and re-indexing."""
    rag.save_params(db, body.model_dump())
    return _rag_settings_out(db)


@router.delete("/rag/settings", response_model=RagSettingsOut)
def reset_rag_settings(db: Session = Depends(get_db)):
    rag.reset_params(db)
    return _rag_settings_out(db)


@router.post("/rag/query", response_model=RagQueryOut)
def rag_query(body: RagQueryIn, db: Session = Depends(get_db)):
    """Playground: retrieval (and optionally the answer) for one question, showing every step. Nothing is saved."""
    params = rag.get_params(db)
    top_k = body.top_k or params["rag_top_k"]
    cutoff = params["rag_min_score"] if body.min_score is None else body.min_score
    timings: dict = {}

    t0 = perf_counter()
    hits = rag.retrieve(db, body.query, top_k, timings)
    used = [h for h in hits if h.score >= cutoff]
    chunks = [ChunkOut(**h.as_dict(), used=h.score >= cutoff) for h in hits]

    answer = prompt = note = None
    if not hits:
        note = "The knowledge base is empty. Upload documents first."
    elif not used:
        note = f"No chunk scored at least {cutoff}, so the LLM would get no excerpts."
    if body.generate and hits:
        t1 = perf_counter()
        answer, prompt = agent.generate(used, [{"role": "user", "content": body.query}], params["answer_max_chars"], app_settings.event_name(db))
        timings["llm_ms"] = round((perf_counter() - t1) * 1000, 1)
        if answer is None:
            providers = llm.configured_providers()
            note = (
                "All LLM providers failed (" + ", ".join(providers) + "). Showing retrieval only."
                if providers
                else "No LLM API key configured (ANTHROPIC_API_KEY / OPENAI_API_KEY / GROQ_API_KEY). Showing retrieval only."
            )
    timings["total_ms"] = round((perf_counter() - t0) * 1000, 1)

    return RagQueryOut(
        query=body.query,
        params={"top_k": top_k, "min_score": cutoff},
        chunks=chunks,
        answer=answer.text if answer else None,
        provider=answer.provider if answer else None,
        sources=answer.sources if answer else [],
        prompt=prompt,
        note=note,
        timings=timings,
    )
