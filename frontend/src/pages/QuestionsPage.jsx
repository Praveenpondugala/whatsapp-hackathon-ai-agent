import { useState } from "react";
import { fmtDate, plural } from "../store.js";
import { api } from "../api.js";
import useResponses, { groupByCandidate } from "../hooks/useResponses.js";
import useQuestionSets from "../hooks/useQuestionSets.js";
import QuestionSetEditor from "../components/QuestionSetEditor.jsx";
import CandidateForm from "../components/CandidateForm.jsx";
import ResponsesView from "../components/ResponsesView.jsx";
import { useConfirm, useJobFollower, useToast } from "../ui.jsx";
import { hasOptions, QUESTION_TYPES } from "../answers.js";
import { ALL } from "../components/AudiencePicker.jsx";
import JobProgress from "../components/JobProgress.jsx";
import useSendDialog from "../components/SendDialog.jsx";
import { Kpi } from "../components/ui-blocks.jsx";


/**
 * The question set library. Drafts are editable and sent when ready. A sent set is locked so its answers
 * and leaderboard stay meaningful; to ask the same questions again, "Reuse" makes an editable copy (a new
 * round, with its answers kept separately).
 */
export default function QuestionsPage({ onLogout }) {
  const confirm = useConfirm();
  const toast = useToast();
  const { sets, loading, error, reload, importFailed } = useQuestionSets({ onAuthError: onLogout });
  const { answers, reload: reloadAnswers } = useResponses({ onAuthError: onLogout });
  const [tab, setTab] = useState("draft");
  const [search, setSearch] = useState("");
  const [editor, setEditor] = useState(null); // null: closed; { set?: draft being edited, key }
  const [view, setView] = useState(null); // { mode: "responses" | "record" | "byQuestion", id }
  const [pending, setPending] = useState(""); // id of a set with an action in flight
  const { job, follow } = useJobFollower(); // the latest send, with its progress
  const [sendDialog, askAudience] = useSendDialog();

  const openEditor = (set = null) => {
    setEditor({ set, key: Date.now() });
    window.scrollTo({ top: 0 });
  };
  const closeEditor = () => {
    setEditor(null);
    window.scrollTo({ top: 0 });
  };

  // Runs one action on a set at a time; repeated clicks while it runs are ignored. false = it failed.
  const act = async (id, fn) => {
    if (pending) return false;
    setPending(id);
    try {
      return await fn();
    } catch (e) {
      toast.error(e.message);
      return false;
    } finally {
      setPending("");
    }
  };

  // Save the editor's set as a draft: create it the first time (same id, so a retry is safe), update after.
  const saveDraft = (data) => {
    const exists = sets.some((s) => s.id === data.id);
    return exists ? api.updateQuestionSet(data.id, data) : api.createQuestionSet(data);
  };

  // Save and stay in the editor (it now edits the saved draft).
  const onSave = (data) =>
    act(data.id, async () => {
      const saved = await saveDraft(data);
      toast.success("Draft saved.");
      setEditor((e) => (e ? { ...e, set: saved } : e));
      setTab("draft");
      await reload();
      return true;
    });

  const send = async (s) => {
    const n = s.questions.length;
    const manual = s.pacing === "manual";
    const audience = await askAudience({
      title: manual ? "Send question 1" : `Send “${s.title || "Untitled set"}”`,
      message:
        (manual
          ? `Question 1 goes out on WhatsApp now. You send the other ${plural(n - 1, "question")} yourself from the Sent tab, when you're ready.`
          : `${plural(n, "question")} go out on WhatsApp now. Each candidate gets the next question as soon as they answer one.`) +
        " After sending, the set can't be edited, but you can reuse it as a copy or send it to more people.",
      confirmLabel: manual ? "Send question 1" : "Send now",
    });
    if (!audience) return false;
    const job = await api.sendQuestionSet(s.id, audience);
    setTab("sent");
    await reload();
    await follow(job);
    return true;
  };

  // A sent set's released questions to more people: added later, chosen ones, or whoever hasn't finished.
  const resend = async (s) => {
    const audience = await askAudience({
      title: `Send “${s.title || "Untitled set"}” to more candidates`,
      message: "Questions a candidate has already answered, or still has open, aren't sent to them again.",
      confirmLabel: "Send",
      fixedSetId: s.id,
      defaultAudience: { ...ALL, kind: "not_answered", set_id: s.id },
    });
    if (audience) await act(s.id, async () => follow(await api.resendQuestionSet(s.id, audience)));
  };

  const onSend = (data) =>
    act(data.id, async () => {
      const saved = await saveDraft(data); // the draft is kept even if they cancel the send
      setEditor((e) => (e ? { ...e, set: saved } : e));
      await reload();
      if (await send(saved)) closeEditor();
      return true;
    });

  const sendDraft = (s) =>
    act(s.id, async () => {
      if ((await send(s)) && editor?.set?.id === s.id) closeEditor();
    });

  // Manual sets: send the next question to everyone, when the admin is ready.
  const releaseNext = async (s) => {
    const q = s.questions[s.released];
    if (!q) return;
    const audience = await askAudience({
      title: `Send question ${s.released + 1} of ${s.questions.length}`,
      message: `"${q.text}" goes out on WhatsApp now, also to candidates who haven't answered the earlier ones yet.`,
      confirmLabel: `Send question ${s.released + 1}`,
    });
    if (!audience) return;
    await act(s.id, async () => {
      const job = await api.releaseNextQuestion(s.id, audience, s.released); // 409 if someone released it first
      await reload();
      await follow(job);
    });
  };

  const reuse = (s) =>
    act(s.id, async () => {
      const copy = await api.duplicateQuestionSet(s.id);
      await reload();
      setTab("draft");
      openEditor(copy);
      toast.success("Copied to drafts. Edit it if needed, then send it as a new round.");
    });

  const remove = async (s) => {
    const n = s.answers || 0;
    const ok = await confirm({
      title: "Delete question set?",
      message:
        `"${s.title || "Untitled set"}" will be deleted` +
        (s.status === "sent" ? `, with ${plural(n, "answer")}. Candidates still waiting for its questions won't get them.` : "."),
      confirmLabel: "Delete",
      danger: true,
    });
    if (!ok) return;
    await act(s.id, async () => {
      await api.deleteQuestionSet(s.id);
      if (editor?.set?.id === s.id) closeEditor();
      toast.success("Question set deleted.");
      await Promise.all([reload(), reloadAnswers()]);
    });
  };

  const deleteResponse = (setId, row) =>
    act(setId, async () => {
      await api.deleteResponses(setId, row.id);
      await Promise.all([reloadAnswers(), reload()]);
    });

  const current = view && sets.find((s) => s.id === view.id);
  const setAnswers = current ? answers.filter((a) => a.set_id === current.id) : [];
  if (current && view.mode === "record")
    return (
      <CandidateForm
        set={current}
        existing={setAnswers}
        onBack={() => setView({ mode: "responses", id: current.id })}
        onSaved={async () => {
          await Promise.all([reloadAnswers(), reload()]);
          setView({ mode: "responses", id: current.id });
        }}
      />
    );
  if (current && view.mode === "byQuestion")
    return <QuestionAnswers set={current} answers={setAnswers} onBack={() => setView(null)} />;
  if (current && view.mode === "responses")
    return (
      <ResponsesView
        set={current}
        responses={groupByCandidate(setAnswers)}
        onBack={() => setView(null)}
        onRecord={() => setView({ mode: "record", id: current.id })}
        onDelete={(r) => deleteResponse(current.id, r)}
      />
    );

  if (editor)
    return (
      <>
        <QuestionSetEditor key={editor.key} initial={editor.set} onSave={onSave} onSend={onSend} onBack={closeEditor} />
        {sendDialog}
      </>
    );

  const term = search.trim().toLowerCase();
  const matches = (s) =>
    !term || [s.title, ...s.questions.map((q) => q.text)].some((t) => (t || "").toLowerCase().includes(term));
  const drafts = sets.filter((s) => s.status === "draft");
  const sent = sets.filter((s) => s.status === "sent");
  const shown = (tab === "draft" ? drafts : sent).filter(matches);
  const busy = (s) => pending === s.id;
  const open = (s) => (s.status === "draft" ? openEditor(s) : setView({ mode: "responses", id: s.id }));

  return (
    <div className="page">
      <div className="page-head">
        <h2>Questions</h2>
        <span className="spacer" />
        <button className="btn primary" onClick={() => openEditor()}>+ New question set</button>
      </div>

      <section className="kpis three">
        <Kpi icon="form" label="Drafts" value={drafts.length} onClick={() => setTab("draft")} />
        <Kpi tone="violet" icon="rocket" label="Sent" value={sent.length} onClick={() => setTab("sent")} />
        <Kpi tone="green" icon="users" label="Responses" value={sent.reduce((n, x) => n + (x.respondents || 0), 0)} />
      </section>

      {sendDialog}
      <JobProgress job={job} />

      {importFailed > 0 && (
        <p className="error">
          {plural(importFailed, "draft")} saved in this browser by an earlier version couldn't be moved to the server (incomplete questions).
        </p>
      )}

      <section className="card">
        <div className="library-head">
          <div className="seg" role="tablist" aria-label="Question sets">
            <button role="tab" aria-selected={tab === "draft"} className={tab === "draft" ? "on" : ""} onClick={() => setTab("draft")}>
              Drafts <span className="seg-count">{drafts.length}</span>
            </button>
            <button role="tab" aria-selected={tab === "sent"} className={tab === "sent" ? "on" : ""} onClick={() => setTab("sent")}>
              Sent <span className="seg-count">{sent.length}</span>
            </button>
          </div>
          <span className="muted small library-note">
            {tab === "draft" ? "Not sent yet. Open a draft to edit it." : "Sent sets are locked so answers stay accurate. Use Reuse to send them again."}
          </span>
          <input
            className="library-search"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search titles and questions"
            aria-label="Search question sets"
          />
        </div>

        {error && <p className="error">{error}</p>}
        {loading ? (
          <p className="muted small">Loading…</p>
        ) : !shown.length ? (
          <div className="empty-state">
            {term ? (
              <p className="muted">No question sets match “{search.trim()}”.</p>
            ) : tab === "draft" ? (
              <>
                <p><strong>No drafts</strong></p>
                <p className="muted small">Create a question set to start, or reuse one from the Sent tab.</p>
                <button className="btn primary" onClick={() => openEditor()}>+ New question set</button>
              </>
            ) : (
              <p className="muted">Nothing sent yet. Sets you send appear here with their responses.</p>
            )}
          </div>
        ) : (
          <div className="set-list">
            {shown.map((s) => {
              const manualOpen = s.pacing === "manual" && s.status === "sent" && s.released < s.questions.length;
              return (
                <article key={s.id} className="set-card">
                  <div className="set-card-main">
                    <div className="set-card-title">
                      <button className="link-title" onClick={() => open(s)} title={s.status === "draft" ? "Open to edit" : "Open responses"}>
                        {s.title || "Untitled set"}
                      </button>
                      <span className={`badge ${s.status === "sent" ? "ok" : "warn"}`}>{s.status === "sent" ? "Sent" : "Draft"}</span>
                      {s.pacing === "manual" && (
                        <span className="badge" title="You send each question yourself">
                          {s.status === "sent" ? `${s.released} of ${s.questions.length} questions sent` : "You send each question"}
                        </span>
                      )}
                    </div>
                    <ol className="q-summary">
                      {s.questions.map((q, i) => {
                        const waiting = s.status === "sent" && i >= s.released;
                        return (
                          <li key={q.id} className={waiting ? "not-released" : ""}>
                            <span className="q-summary-text">{q.text}</span>
                            <span className={`type-tag ${q.type}`}>{QUESTION_TYPES[q.type]?.short || q.type}</span>
                            {waiting && <span className="badge">not sent yet</span>}
                          </li>
                        );
                      })}
                    </ol>
                    <p className="muted small set-card-meta">
                      {s.status === "sent"
                        ? `Sent ${fmtDate(s.sent_at)} · ${plural(s.respondents, "candidate")} responded`
                        : `${plural(s.questions.length, "question")} · last saved ${fmtDate(s.updated_at)}`}
                      {s.copied_from && " · reused from an earlier set"}
                    </p>
                  </div>
                  <div className="set-card-actions">
                    {s.status === "draft" ? (
                      <>
                        <button className="btn small" onClick={() => openEditor(s)} disabled={!!pending}>Edit</button>
                        <button className="btn small primary" onClick={() => sendDraft(s)} disabled={!!pending}>
                          {busy(s) ? "Working…" : "Send…"}
                        </button>
                        <button className="btn small" onClick={() => reuse(s)} disabled={!!pending} title="Make a copy of this draft">Duplicate</button>
                      </>
                    ) : (
                      <>
                        {manualOpen && (
                          <button className="btn small primary" onClick={() => releaseNext(s)} disabled={!!pending}>
                            {busy(s) ? "Sending…" : `Send question ${s.released + 1}…`}
                          </button>
                        )}
                        <button className={`btn small ${manualOpen ? "" : "primary"}`} onClick={() => setView({ mode: "responses", id: s.id })}>
                          Responses ({s.respondents})
                        </button>
                        <button className="btn small" onClick={() => setView({ mode: "byQuestion", id: s.id })}>Answers by question</button>
                        <button className="btn small" onClick={() => resend(s)} disabled={!!pending} title="Send the questions sent so far to candidates who don't have them yet">
                          Send to more…
                        </button>
                        <button className="btn small" onClick={() => reuse(s)} disabled={!!pending} title="Copy these questions into a new draft to send again">
                          {busy(s) ? "Copying…" : "Reuse"}
                        </button>
                      </>
                    )}
                    <button className="btn small danger" onClick={() => remove(s)} disabled={!!pending}>Delete</button>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}

/** Every question of a sent set, with the candidates who answered it. */
function QuestionAnswers({ set, answers, onBack }) {
  return (
    <div className="page">
      <div className="page-head">
        <button className="btn small" onClick={onBack}>← Back</button>
        <h2>{set.title || "Question set"}</h2>
        <span className="muted small">Sent {fmtDate(set.sent_at)}</span>
      </div>
      {set.questions.map((q, i) => {
        const rows = answers.filter((a) => a.question_id === q.id);
        return (
          <section key={q.id} className="card">
            <h3>{i + 1}. {q.text}</h3>
            <p className="muted small">
              {QUESTION_TYPES[q.type]?.label || q.type}
              {hasOptions(q) && ` · ${q.options.join(" / ")}`} · <strong>{rows.length} answered</strong>
            </p>
            {!rows.length ? (
              <p className="muted small">Nobody has answered this question yet.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Name</th><th>Phone No</th><th>Email</th><th>Answer</th><th>Answered</th></tr>
                  </thead>
                  <tbody>
                    {rows.map((a) => (
                      <tr key={a.id}>
                        <td>{a.name || <span className="muted">—</span>}</td>
                        <td className="mono">{a.phone || <span className="muted">—</span>}</td>
                        <td>{a.email || <span className="muted">—</span>}</td>
                        <td className="answer-cell">
                          <strong>{a.answer}</strong>
                          {a.source === "admin" && <span className="badge source-admin" title="Entered by an admin">admin</span>}
                        </td>
                        <td className="small">{fmtDate(a.answered_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
