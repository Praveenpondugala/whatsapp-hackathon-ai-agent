import { useEffect, useRef, useState } from "react";
import { api, AuthError } from "../api.js";
import WaText from "../components/WaText.jsx";

const randomPhone = () => "9199" + Math.floor(10000000 + Math.random() * 89999999);

/** Chat with the real WhatsApp flow (registration, RAG answers, team formation) without sending anything. */
export default function TestBotPage({ onLogout }) {
  const [phone, setPhone] = useState(randomPhone);
  const [log, setLog] = useState([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const endRef = useRef(null);

  // Block body on purpose: an effect may only return a cleanup function, and in current Chrome
  // scrollIntoView() returns a Promise, which React would then call on cleanup ("n is not a function").
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [log]);

  const send = async (msg, replyId = "") => {
    msg = msg.trim();
    if ((!msg && !replyId) || sending) return;
    setText("");
    setError("");
    setLog((l) => [...l, { role: "user", text: msg }]);
    setSending(true);
    try {
      const res = await api.simulate(phone, replyId ? "" : msg, replyId);
      setLog((l) => [
        ...l,
        ...res.messages.map((m) =>
          m.to === phone
            ? { role: "assistant", text: m.text, buttons: m.buttons, provider: m.provider, sources: m.sources }
            : { role: "notice", text: `📨 To +${m.to}: ${m.text}` }
        ),
      ]);
    } catch (err) {
      if (err instanceof AuthError) onLogout?.();
      else setError(err.message);
    } finally {
      setSending(false);
    }
  };

  let lastBot = -1; // index of the latest bot message (Array.findLastIndex isn't in older Safari)
  log.forEach((m, i) => {
    if (m.role === "assistant") lastBot = i;
  });

  return (
    <div className="page tester-page">
      <div className="page-head">
        <h2>Test Bot</h2>
        <span className="spacer" />
        <button className="btn small" onClick={() => (setPhone(randomPhone()), setLog([]))}>New number</button>
      </div>
      <p className="muted small">
        Chatting as <span className="mono">+{phone}</span>. This runs the real WhatsApp flow and saves the participant, but
        nothing is sent to WhatsApp. Use <b>New number</b> to register a teammate and join with the code.
      </p>
      {error && <div className="error">{error}</div>}
      <section className="card">
        <div className="chat-log">
          {!log.length && <p className="muted small">Say “hi” to register, or ask a question about the event.</p>}
          {log.map((m, i) =>
            m.role === "notice" ? (
              <div key={i} className="chat-notice">{m.text}</div>
            ) : (
              <div key={i} className={`bubble-group ${m.role}`}>
                <div className={`bubble ${m.role}`}>
                  <div className="bubble-text"><WaText text={m.text} /></div>
                  {m.role === "assistant" && m.provider && (
                    <div className="bubble-meta">
                      via {m.provider}
                      {m.sources?.length > 0 && <> · 📄 {m.sources.join(", ")}</>}
                    </div>
                  )}
                </div>
                {m.buttons?.length > 0 && (
                  <div className="reply-buttons">
                    {m.buttons.map((b) => (
                      <button key={b.id} className="btn small" disabled={sending || i !== lastBot} onClick={() => send(b.title, b.id)}>
                        {b.title}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )
          )}
          {sending && <div className="bubble assistant typing">…</div>}
          <div ref={endRef} />
        </div>
        <form className="chat-input" onSubmit={(e) => (e.preventDefault(), send(text))}>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message…" />
          <button className="btn primary" disabled={sending}>Send</button>
        </form>
      </section>
    </div>
  );
}
