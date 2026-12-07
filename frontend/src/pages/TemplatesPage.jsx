import { useCallback, useEffect, useRef, useState } from "react";
import { api, AuthError } from "../api.js";
import { fmtDate, newId } from "../store.js";
import { useConfirm, usePrompt } from "../ui.jsx";

// Template configs are plain JSON, so a JSON round-trip is a safe deep copy (structuredClone isn't in older Safari).
const clone = (v) => JSON.parse(JSON.stringify(v));

const FIELDS = [
  ["name", "Name"],
  ["email", "Email"],
  ["student_id", "Student ID"],
  ["phone", "Phone"],
  ["custom", "Custom field"],
];
const TYPES = [
  ["text", "Text"],
  ["email", "Email"],
  ["number", "Number"],
  ["phone", "Phone"],
  ["choice", "Choice (buttons)"],
];
const MESSAGES = [
  ["welcome", "Welcome message", "Use {event} for the event name (set it in Settings)."],
  ["already_registered", "Already registered", "Use {name} and {team}."],
  ["closed", "Registration closed", "Sent when no template is active."],
  ["summary_intro", "Summary heading", ""],
  ["summary_question", "Summary question", ""],
  ["confirm_button", "Confirm button", "Max 20 characters."],
  ["edit_button", "Edit button", "Max 20 characters."],
  ["cancel_button", "Cancel button", "Max 20 characters."],
  ["confirmed", "After confirming", "Use {event}."],
  ["cancelled", "After cancelling", ""],
];

// The messages, grouped by when the candidate sees them.
const MESSAGE_GROUPS = [
  { title: "Starting & status", hint: "When someone messages the bot.", keys: ["welcome", "already_registered", "closed"] },
  { title: "Review screen", hint: "Shown after the last question so they can check their answers.", keys: ["summary_intro", "summary_question"] },
  { title: "Review buttons", hint: "Button labels on WhatsApp: 20 characters at most.", keys: ["confirm_button", "edit_button", "cancel_button"], inline: true },
  { title: "After the candidate decides", hint: "Their last message from the registration.", keys: ["confirmed", "cancelled"] },
];

const blankQuestion =() => ({ id: "c" + newId(), title: "", label: "", field: "custom", type: "text", required: true });

export default function TemplatesPage({ onLogout }) {
  const confirm = useConfirm();
  const askName = usePrompt();
  const [templates, setTemplates] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [draft, setDraft] = useState(null); // { id, name, config }
  const [dirty, setDirty] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const flash = (m) => {
    setNotice(m);
    setTimeout(() => setNotice(""), 3000);
  };

  const call = useCallback(
    async (fn) => {
      try {
        const r = await fn();
        setError("");
        return r ?? true;
      } catch (err) {
        if (err instanceof AuthError) onLogout?.();
        else setError(err.message);
        return null;
      }
    },
    [onLogout]
  );

  const load = useCallback(
    async (selectId) => {
      const list = await call(() => api.templates());
      if (!list) return;
      setTemplates(list);
      const pick = list.find((t) => t.id === selectId) || list.find((t) => t.is_active) || list[0];
      if (pick) {
        setSelectedId(pick.id);
        setDraft(clone({ id: pick.id, name: pick.name, config: pick.config }));
        setDirty(false);
      }
    },
    [call]
  );

  useEffect(() => {
    load();
  }, [load]);

  const select = async (t) => {
    if (dirty && !(await confirm({ title: "Discard unsaved changes?", confirmLabel: "Discard", danger: true }))) return;
    setSelectedId(t.id);
    setDraft(clone({ id: t.id, name: t.name, config: t.config }));
    setDirty(false);
  };

  const change = (fn) => {
    setDraft((d) => {
      const next = clone(d);
      fn(next.config, next);
      return next;
    });
    setDirty(true);
  };

  const save = async () => {
    const r = await call(() => api.updateTemplate(draft.id, draft.name, draft.config));
    if (r) {
      flash("Template saved.");
      load(draft.id);
    }
  };

  const createNew = async (base) => {
    const name = await askName({
      title: base ? "Duplicate template" : "New template",
      label: "Template name",
      defaultValue: base ? `${base.name} (copy)` : "New registration template",
      confirmLabel: base ? "Duplicate" : "Create",
    });
    if (!name) return;
    const config = base ? base.config : await call(() => api.defaultTemplate());
    if (!config) return;
    const r = await call(() => api.createTemplate(name, config));
    if (r) load(r.id);
  };

  const toggleActive = async (t) => {
    if (t.is_active && !(await confirm({ title: "Close registration?", message: "Nobody can register until another template is active.", confirmLabel: "Deactivate", danger: true }))) return;
    if (await call(() => api.activateTemplate(t.id, !t.is_active))) {
      flash(t.is_active ? "Registration closed." : `"${t.name}" is now active.`);
      load(selectedId);
    }
  };

  const remove = async (t) => {
    if (!(await confirm({ title: "Delete template?", message: `"${t.name}" will be deleted.`, confirmLabel: "Delete", danger: true }))) return;
    if (await call(() => api.deleteTemplate(t.id))) load();
  };

  const selected = templates.find((t) => t.id === selectedId);
  const cfg = draft?.config;

  return (
    <div className="page">
      <div className="page-head">
        <h2>Registration Template</h2>
        {notice && <span className="notice">{notice}</span>}
        <span className="spacer" />
        <button className="btn" onClick={() => createNew(null)}>+ New template</button>
      </div>
      {error && <div className="error">{error}</div>}

      <section className="card">
        <h3>Templates</h3>
        <p className="muted small">
          Only one template can be active. It runs when someone scans the QR code. With none active, registration is closed.
        </p>
        <div className="q-list">
          {templates.map((t) => (
            <article key={t.id} className={`q-item ${t.id === selectedId ? "selected" : ""}`}>
              <div className="q-body">
                <p className="q-text">
                  {t.name} {t.is_active ? <span className="badge ok">Active</span> : <span className="badge">Inactive</span>}
                </p>
                <p className="muted small">
                  {t.config.questions.length} candidate question{t.config.questions.length === 1 ? "" : "s"}
                  {t.config.team.enabled ? ` · team of ${t.config.team.min_members + 1}–${t.config.team.max_members + 1}` : " · no team"} · updated{" "}
                  {fmtDate(t.updated_at)}
                </p>
              </div>
              <div className="q-actions">
                <button className="btn small" onClick={() => select(t)} disabled={t.id === selectedId}>Edit</button>
                <button className={`btn small ${t.is_active ? "" : "primary"}`} onClick={() => toggleActive(t)}>
                  {t.is_active ? "Deactivate" : "Activate"}
                </button>
                <button className="btn small" onClick={() => createNew(t)}>Duplicate</button>
                <button className="btn small danger" onClick={() => remove(t)} disabled={t.is_active}>Delete</button>
              </div>
            </article>
          ))}
          {!templates.length && <p className="muted small">No templates yet. Click “+ New template”.</p>}
        </div>
      </section>

      {draft && (
        <div className="template-grid">
          <div>
            <section className="card tpl-bar">
              <label className="tpl-name">
                <span className="muted small">Template name</span>
                <input
                  value={draft.name}
                  onChange={(e) => {
                    setDraft({ ...draft, name: e.target.value });
                    setDirty(true);
                  }}
                  aria-label="Template name"
                />
              </label>
              {selected?.is_active ? (
                <span className="badge ok" title="Changes apply to new registrations">● Active</span>
              ) : (
                <span className="badge">Inactive</span>
              )}
              <span className={`save-state ${dirty ? "dirty" : ""}`}>{dirty ? "Unsaved changes" : "All changes saved"}</span>
              <span className="spacer" />
              <button className="btn primary" onClick={save} disabled={!dirty}>Save template</button>
            </section>

            <section className="card">
              <h3 className="tpl-step"><span className="step-num">1</span> Candidate questions</h3>
              <p className="muted small">Asked one at a time to the person who scans the QR code (the team leader).</p>
              <QuestionList questions={cfg.questions} onChange={(qs) => change((c) => (c.questions = qs))} allowAutofill />
            </section>

            <section className="card">
              <h3 className="tpl-step"><span className="step-num">2</span> Team details</h3>
              <label className="check">
                <input type="checkbox" checked={cfg.team.enabled} onChange={(e) => change((c) => (c.team.enabled = e.target.checked))} />
                Ask for a team and teammates
              </label>
              {cfg.team.enabled && (
                <>
                  <label className="field">
                    Team name question
                    <input value={cfg.team.name_question} onChange={(e) => change((c) => (c.team.name_question = e.target.value))} />
                  </label>
                  <label className="field">
                    “How many teammates” question
                    <input value={cfg.team.count_question} onChange={(e) => change((c) => (c.team.count_question = e.target.value))} />
                  </label>
                  <div className="add-row">
                    <label className="field">
                      Min teammates (besides leader)
                      <input type="number" min={0} max={9} value={cfg.team.min_members}
                        onChange={(e) => change((c) => (c.team.min_members = Math.max(0, Number(e.target.value) || 0)))} />
                    </label>
                    <label className="field">
                      Max teammates (besides leader)
                      <input type="number" min={0} max={9} value={cfg.team.max_members}
                        onChange={(e) => change((c) => (c.team.max_members = Math.max(0, Number(e.target.value) || 0)))} />
                    </label>
                  </div>
                  <p className="muted small">
                    Team size: {cfg.team.min_members + 1}–{Math.max(cfg.team.min_members, cfg.team.max_members) + 1} people including the leader.
                    {cfg.team.min_members === cfg.team.max_members && " The count question is skipped because min and max are equal."}
                  </p>
                  <h4>Questions asked for each teammate</h4>
                  <p className="muted small">Use {"{n}"} in the wording for the teammate number, e.g. “Teammate {"{n}"}: what's their email?”</p>
                  <QuestionList
                    questions={cfg.team.member_questions}
                    onChange={(qs) => change((c) => (c.team.member_questions = qs))}
                  />
                </>
              )}
            </section>

            <section className="card">
              <h3 className="tpl-step"><span className="step-num">3</span> Review &amp; messages</h3>
              <p className="muted small">What the bot says around the questions. Changes show in the preview straight away.</p>
              {MESSAGE_GROUPS.map(({ title, hint, keys, inline }) => (
                <div key={title} className="msg-group">
                  <div className="msg-group-head">
                    <h4>{title}</h4>
                    <span className="muted small">{hint}</span>
                  </div>
                  {title === "Review screen" && (
                    <label className="check">
                      <input type="checkbox" checked={cfg.allow_edit} onChange={(e) => change((c) => (c.allow_edit = e.target.checked))} />
                      Let candidates edit their answers before confirming
                    </label>
                  )}
                  <div className={inline ? "msg-buttons" : "msg-fields"}>
                    {keys.map((key) => {
                      const [, label, tip] = MESSAGES.find(([k]) => k === key);
                      const value = cfg.messages[key] || "";
                      const set = (e) => change((c) => (c.messages[key] = e.target.value));
                      return (
                        <label key={key} className="field">
                          <span className="msg-label">
                            {label}
                            {inline ? <span className="hint">{value.length}/20</span> : tip && <span className="hint">{tip}</span>}
                          </span>
                          {inline ? (
                            <input value={value} maxLength={20} onChange={set} />
                          ) : (
                            <textarea rows={2} maxLength={1000} value={value} onChange={set} />
                          )}
                        </label>
                      );
                    })}
                  </div>
                </div>
              ))}
            </section>
          </div>

          <Preview config={cfg} call={call} />
        </div>
      )}
    </div>
  );
}

function QuestionList({ questions, onChange, allowAutofill = false }) {
  const update = (i, patch) => onChange(questions.map((q, j) => (j === i ? { ...q, ...patch } : q)));
  const move = (i, d) => {
    const next = [...questions];
    const j = i + d;
    if (j < 0 || j >= next.length) return;
    [next[i], next[j]] = [next[j], next[i]];
    onChange(next);
  };
  return (
    <>
      {questions.map((q, i) => (
        <div key={q.id} className="q-block">
          <div className="q-block-head">
            <span className="q-block-num">Q{i + 1}</span>
            <input value={q.title || ""} onChange={(e) => update(i, { title: e.target.value })} placeholder="Short title (e.g. Student ID)" maxLength={24} />
            <span className="spacer" />
            <button type="button" className="btn small" onClick={() => move(i, -1)} disabled={i === 0} aria-label="Move up">↑</button>
            <button type="button" className="btn small" onClick={() => move(i, 1)} disabled={i === questions.length - 1} aria-label="Move down">↓</button>
            <button type="button" className="btn small danger" onClick={() => onChange(questions.filter((_, j) => j !== i))}>Remove</button>
          </div>
          <textarea rows={2} value={q.label} onChange={(e) => update(i, { label: e.target.value })} placeholder="Question the bot sends" />
          <div className="add-row">
            <label className="field">
              Saves to
              <select value={q.field} onChange={(e) => update(i, { field: e.target.value })}>
                {FIELDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <label className="field">
              Answer type
              <select value={q.type} onChange={(e) => update(i, { type: e.target.value })}>
                {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <label className="check">
              <input type="checkbox" checked={q.required !== false} onChange={(e) => update(i, { required: e.target.checked })} />
              Required
            </label>
            {allowAutofill && q.field === "phone" && (
              <label className="check">
                <input type="checkbox" checked={!!q.autofill} onChange={(e) => update(i, { autofill: e.target.checked })} />
                Use their WhatsApp number (don't ask)
              </label>
            )}
          </div>
          {q.type === "choice" && (
            <label className="field">
              Options (comma separated, max 10)
              <input
                value={(q.options || []).join(", ")}
                onChange={(e) => update(i, { options: e.target.value.split(",").map((s) => s.trimStart()) })}
                placeholder="e.g. AI, Web, Mobile"
              />
            </label>
          )}
          {["text", "number"].includes(q.type) && q.field !== "name" && (
            <div className="add-row">
              <label className="field">
                Format (regex, optional)
                <input value={q.pattern || ""} onChange={(e) => update(i, { pattern: e.target.value })} placeholder="e.g. [0-9]{2}[A-Z]{2}[0-9]{4}" />
              </label>
              <label className="field">
                Message if format is wrong
                <input value={q.pattern_error || ""} onChange={(e) => update(i, { pattern_error: e.target.value })} placeholder="e.g. Student ID looks like 21CS1234" />
              </label>
              <label className="field">
                Min length
                <input type="number" min={0} value={q.min_len || ""} onChange={(e) => update(i, { min_len: Number(e.target.value) || 0 })} />
              </label>
              <label className="field">
                Max length
                <input type="number" min={0} value={q.max_len || ""} onChange={(e) => update(i, { max_len: Number(e.target.value) || 0 })} />
              </label>
            </div>
          )}
        </div>
      ))}
      <div className="add-row">
        <button type="button" className="btn" onClick={() => onChange([...questions, blankQuestion()])}>+ Add question</button>
      </div>
    </>
  );
}

/** Chat with the unsaved template exactly as WhatsApp would, without saving anything. */
function Preview({ config, call }) {
  const [log, setLog] = useState([]);
  const [state, setState] = useState(null);
  const [text, setText] = useState("");
  const [done, setDone] = useState(false);
  const endRef = useRef(null);

  const send = async (msgText, replyId = "") => {
    const isStart = !state && !done;
    const r = await call(() => api.previewTemplate(config, isStart ? null : state, msgText, replyId));
    if (!r) return;
    setLog((l) => [...l, ...(msgText ? [{ me: true, text: msgText }] : []), ...r.messages]);
    setState(r.state);
    setDone(!r.state || r.confirmed);
    setTimeout(() => endRef.current?.scrollIntoView({ block: "end" }), 30);
  };

  const reset = () => {
    setLog([]);
    setState(null);
    setDone(false);
  };

  return (
    <section className="card preview">
      <div className="page-head">
        <h3>Preview</h3>
        <span className="muted small">Uses your unsaved changes · nothing is saved</span>
        <span className="spacer" />
        <button className="btn small" onClick={reset}>Reset</button>
      </div>
      <div className="chat">
        {!log.length && (
          <button className="btn primary" onClick={() => send("Register for this hackathon")}>▶ Start as a candidate</button>
        )}
        {log.map((m, i) => (
          <div key={i} className={`bubble ${m.me ? "me" : "bot"}`}>
            <div className="bubble-text">{m.text}</div>
            {m.buttons && (
              <div className="bubble-actions">
                {m.buttons.map((b) => (
                  <button key={b.id} className="btn small" disabled={done || i !== lastBot(log)} onClick={() => send(b.title, b.id)}>{b.title}</button>
                ))}
              </div>
            )}
            {m.rows && (
              <div className="bubble-actions list">
                {m.rows.map((r) => (
                  <button key={r.id} className="btn small" disabled={done || i !== lastBot(log)} onClick={() => send(r.title, r.id)}>
                    {r.title}
                    {r.description && <span className="muted small"> · {r.description}</span>}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
        {done && log.length > 0 && <p className="muted small">Conversation finished. Press Reset to try again.</p>}
        <div ref={endRef} />
      </div>
      {log.length > 0 && !done && (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (!text.trim()) return;
            send(text.trim());
            setText("");
          }}
        >
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a reply…" autoFocus />
          <button className="btn primary">Send</button>
        </form>
      )}
    </section>
  );
}

const lastBot = (log) => {
  for (let i = log.length - 1; i >= 0; i--) if (!log[i].me) return i;
  return -1;
};
