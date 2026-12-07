import { useMemo, useState } from "react";
import { newId } from "../store.js";
import { useConfirm, useToast } from "../ui.jsx";
import { deliveryNote, hasOptions, OPTION_MAX, QUESTION_MAX, QUESTION_TYPES } from "../answers.js";
import AutoTextarea from "./AutoTextarea.jsx";
import QuestionPreview from "./QuestionPreview.jsx";
import WaTextarea from "./WaTextarea.jsx";

const blankQuestion = (type) => ({ id: newId(), type, text: "", options: hasOptions({ type }) ? ["", ""] : [], correct: [] });

const PLACEHOLDER = {
  poll: "e.g. Which track do you want to join?",
  multi: "e.g. Which technologies have you used?",
  text: "e.g. Describe your project idea in 2–3 lines.",
};

const snapshot = (title, pacing, questions) => JSON.stringify({ title, pacing, questions });

/**
 * Full-page editor for a draft question set, in three steps: details, questions (each with a live
 * WhatsApp preview), and how the questions are sent. Save keeps it as a draft; Send saves, then sends.
 */
export default function QuestionSetEditor({ initial, onSave, onSend, onBack }) {
  const toast = useToast();
  const confirm = useConfirm();
  // One id for the life of this editor, so a repeated save updates the same draft instead of creating another.
  const [setId] = useState(() => initial?.id || newId());
  const [busy, setBusy] = useState("");
  const [title, setTitle] = useState(initial?.title || "");
  const [pacing, setPacing] = useState(initial?.pacing === "manual" ? "manual" : "auto");
  const [questions, setQuestions] = useState(() =>
    initial?.questions?.length
      ? initial.questions.map((q) => ({ ...q, options: [...(q.options || [])], correct: [...(q.correct || [])] }))
      : [blankQuestion("poll")]
  );
  const [saved, setSaved] = useState(() => snapshot(title, pacing, questions));
  const dirty = useMemo(() => snapshot(title, pacing, questions) !== saved, [title, pacing, questions, saved]);

  const update = (id, patch) => setQuestions((qs) => qs.map((q) => (q.id === id ? { ...q, ...patch } : q)));
  const add = (type) => setQuestions((qs) => [...qs, blankQuestion(type)]);
  const changeType = (q, type) =>
    update(q.id, {
      type,
      options: hasOptions({ type }) ? (q.options.length ? q.options : ["", ""]) : q.options,
      // single <-> multiple keeps the marked options (single keeps only the first); text answers are free text
      correct: hasOptions(q) && hasOptions({ type }) ? (type === "poll" ? (q.correct || []).slice(0, 1) : q.correct || []) : [],
    });
  const remove = async (q, i) => {
    if (q.text.trim() || q.options.some((o) => o.trim())) {
      const ok = await confirm({ title: `Delete question ${i + 1}?`, message: q.text.trim() || "This question", confirmLabel: "Delete", danger: true });
      if (!ok) return;
    }
    setQuestions((qs) => qs.filter((x) => x.id !== q.id));
  };
  const move = (index, dir) =>
    setQuestions((qs) => {
      const next = [...qs];
      const j = index + dir;
      if (j < 0 || j >= next.length) return qs;
      [next[index], next[j]] = [next[j], next[index]];
      return next;
    });

  const editOption = (q, j, value) => {
    const old = q.options[j].trim();
    update(q.id, {
      options: q.options.map((x, k) => (k === j ? value : x)),
      // keep the "correct" mark on this option while its text is edited
      correct: old && (q.correct || []).includes(old) ? q.correct.map((c) => (c === old ? value.trim() : c)) : q.correct,
    });
  };
  const removeOption = (q, j) =>
    update(q.id, {
      options: q.options.filter((_, k) => k !== j),
      correct: (q.correct || []).filter((c) => c !== q.options[j].trim()),
    });
  const toggleCorrect = (q, o) => {
    const c = q.correct || [];
    if (q.type === "poll") return update(q.id, { correct: c.includes(o) ? [] : [o] });
    update(q.id, { correct: c.includes(o) ? c.filter((x) => x !== o) : [...c, o] });
  };

  // Returns cleaned data, or null after telling the admin what's wrong.
  const collect = () => {
    const cleaned = questions.map((q) => {
      const options = hasOptions(q) ? q.options.map((o) => o.trim()).filter(Boolean) : [];
      return {
        id: q.id,
        type: q.type,
        text: q.text.trim(),
        options,
        correct: hasOptions(q)
          ? options.filter((o) => (q.correct || []).map((c) => c.trim()).includes(o))
          : (q.correct || []).map((c) => c.trim()).filter(Boolean),
      };
    });
    if (!cleaned.length) return toast.error("Add at least one question."), null;
    for (const [i, q] of cleaned.entries()) {
      if (!q.text) return toast.error(`Question ${i + 1}: write the question.`), null;
      if (hasOptions(q)) {
        if (q.options.length < 2) return toast.error(`Question ${i + 1}: add at least 2 options.`), null;
        if (q.options.length > 10) return toast.error(`Question ${i + 1}: WhatsApp allows at most 10 options.`), null;
        if (q.options.some((o) => o.length > OPTION_MAX))
          return toast.error(`Question ${i + 1}: an option is longer than ${OPTION_MAX} characters.`), null;
        if (new Set(q.options.map((o) => o.toLowerCase())).size !== q.options.length)
          return toast.error(`Question ${i + 1}: two options are the same.`), null;
      }
    }
    return { id: setId, title: title.trim(), questions: cleaned, pacing };
  };

  const submit = async (action, fn) => {
    if (busy) return;
    const data = collect();
    if (!data) return;
    setBusy(action);
    try {
      if ((await fn(data)) !== false) setSaved(snapshot(title, pacing, questions));
    } finally {
      setBusy("");
    }
  };

  const back = async () => {
    if (dirty && !(await confirm({ title: "Leave without saving?", message: "Your changes to this question set will be lost.", confirmLabel: "Leave", danger: true })))
      return;
    onBack();
  };

  const isNew = !initial?.id;
  return (
    <div className="page editor-page">
      <div className="page-head">
        <button className="btn small" onClick={back} disabled={!!busy}>← Question sets</button>
        <h2>{isNew ? "New question set" : `Edit draft${initial.title ? `: ${initial.title}` : ""}`}</h2>
        <span className={`save-state ${dirty ? "dirty" : ""}`}>{dirty ? "Unsaved changes" : isNew ? "Not saved yet" : "All changes saved"}</span>
      </div>

      <section className="card editor-step">
        <h3><span className="step-num">1</span> Details</h3>
        <label className="field">
          Title
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Day 1 check-in" maxLength={200} />
          <span className="hint">Shown at the top of every question on WhatsApp, and used to find this set later.</span>
        </label>
      </section>

      <section className="card editor-step">
        <h3><span className="step-num">2</span> Questions <span className="muted small">({questions.length})</span></h3>
        <p className="muted small step-intro">
          Candidates get these one at a time on WhatsApp. The preview beside each question shows exactly what they will see.
        </p>

        {questions.map((q, i) => (
          <div key={q.id} className="q-card">
            <div className="q-card-head">
              <span className="q-card-num">Question {i + 1}</span>
              <label className="type-select">
                <span className="sr-only">Answer type</span>
                <select value={q.type} onChange={(e) => changeType(q, e.target.value)}>
                  {Object.entries(QUESTION_TYPES).map(([type, t]) => (
                    <option key={type} value={type}>{t.label}</option>
                  ))}
                </select>
              </label>
              <span className="spacer" />
              <button type="button" className="btn small icon" onClick={() => move(i, -1)} disabled={i === 0} title="Move up" aria-label={`Move question ${i + 1} up`}>↑</button>
              <button type="button" className="btn small icon" onClick={() => move(i, 1)} disabled={i === questions.length - 1} title="Move down" aria-label={`Move question ${i + 1} down`}>↓</button>
              <button type="button" className="btn small danger" onClick={() => remove(q, i)} disabled={questions.length === 1} title={questions.length === 1 ? "A set needs at least one question" : ""}>
                Delete
              </button>
            </div>

            <div className="q-card-body">
              <div className="q-card-form">
                <p className="hint type-hint">{QUESTION_TYPES[q.type].hint}</p>
                <label className="field">
                  Question
                  <WaTextarea grow value={q.text} onChange={(text) => update(q.id, { text })} placeholder={PLACEHOLDER[q.type]} maxLength={QUESTION_MAX} aria-label="Question" />
                </label>

                {q.type === "text" ? (
                  <label className="field">
                    Accepted answers for scoring <span className="hint">(optional)</span>
                    <input
                      value={(q.correct || []).join(", ")}
                      onChange={(e) => update(q.id, { correct: e.target.value.split(",").map((s) => s.trimStart()) })}
                      placeholder="e.g. Python, python3"
                    />
                    <span className="hint">Separate with commas. Matching ignores capital letters. Leave empty if this question isn't scored.</span>
                  </label>
                ) : (
                  <div className="field">
                    <span>Options <span className="hint">({q.options.length}/10)</span></span>
                    {q.options.map((o, j) => {
                      const marked = !!o.trim() && (q.correct || []).includes(o.trim());
                      return (
                        <div className={`option-row ${marked ? "is-correct" : ""}`} key={j}>
                          <span className="option-num">{j + 1}</span>
                          <AutoTextarea singleLine value={o} onChange={(e) => editOption(q, j, e.target.value)} placeholder={`Option ${j + 1}`} maxLength={OPTION_MAX} aria-label={`Option ${j + 1}`} />
                          <button
                            type="button"
                            className={`btn small correct-toggle ${marked ? "on" : ""}`}
                            onClick={() => toggleCorrect(q, o.trim())}
                            disabled={!o.trim()}
                            aria-pressed={marked}
                            title="Mark as a correct answer (used for the leaderboard)"
                          >
                            {marked ? "✓ Correct" : "Mark correct"}
                          </button>
                          <button type="button" className="btn small icon danger" onClick={() => removeOption(q, j)} disabled={q.options.length <= 2} aria-label={`Remove option ${j + 1}`} title="Remove option">
                            ✕
                          </button>
                        </div>
                      );
                    })}
                    <div className="option-foot">
                      <button type="button" className="btn small" onClick={() => update(q.id, { options: [...q.options, ""] })} disabled={q.options.length >= 10}>
                        + Add option
                      </button>
                      <span className="hint">
                        {(q.correct || []).filter(Boolean).length === 0
                          ? "No correct answer marked: this question isn't scored on the leaderboard."
                          : q.type === "multi"
                            ? "Scored correct only when a candidate picks exactly the marked options."
                            : "Scored on the leaderboard."}
                      </span>
                    </div>
                    <p className="hint">📱 {deliveryNote(q)}</p>
                  </div>
                )}
              </div>
              <QuestionPreview title={title} number={i + 1} total={questions.length} question={q} />
            </div>
          </div>
        ))}

        <div className="add-row">
          <span className="muted small">Add a question:</span>
          <button type="button" className="btn" onClick={() => add("poll")}>+ Single choice</button>
          <button type="button" className="btn" onClick={() => add("multi")}>+ Multiple answers</button>
          <button type="button" className="btn" onClick={() => add("text")}>+ Text answer</button>
        </div>
      </section>

      <section className="card editor-step">
        <h3><span className="step-num">3</span> How should the questions be sent?</h3>
        <div className="pacing">
          <label className={`choice ${pacing === "auto" ? "on" : ""}`}>
            <input type="radio" name={`pacing-${setId}`} checked={pacing === "auto"} onChange={() => setPacing("auto")} />
            <span>
              <strong>Automatically, one after another</strong>
              <span className="hint">Each candidate gets the next question as soon as they answer one.</span>
            </span>
          </label>
          <label className={`choice ${pacing === "manual" ? "on" : ""}`}>
            <input type="radio" name={`pacing-${setId}`} checked={pacing === "manual"} onChange={() => setPacing("manual")} />
            <span>
              <strong>I'll send each question myself</strong>
              <span className="hint">Sending sends question 1 only. You send each next question from the Sent tab when you're ready, e.g. during a live session.</span>
            </span>
          </label>
        </div>
      </section>

      <div className="editor-actions">
        <span className="muted small">
          {questions.length} question{questions.length === 1 ? "" : "s"} · {pacing === "manual" ? "you send each question" : "sent automatically"}
        </span>
        <span className="spacer" />
        <button className="btn" onClick={back} disabled={!!busy}>Cancel</button>
        <button className="btn" onClick={() => submit("save", onSave)} disabled={!!busy}>
          {busy === "save" ? "Saving…" : "Save draft"}
        </button>
        <button className="btn primary" onClick={() => submit("send", onSend)} disabled={!!busy}>
          {busy === "send" ? "Sending…" : pacing === "manual" ? "Save & send question 1…" : "Save & send…"}
        </button>
      </div>
    </div>
  );
}
