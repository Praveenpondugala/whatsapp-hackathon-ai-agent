import WaText from "./WaText.jsx";
import { whatsappMessage } from "../answers.js";

/** A live preview of one question exactly as candidates will see it on WhatsApp. */
export default function QuestionPreview({ title, number, total, question }) {
  const m = whatsappMessage(title, number, total, question);
  return (
    <div className="q-preview" aria-label="WhatsApp preview">
      <span className="q-preview-label">WhatsApp preview</span>
      <div className="wa-preview">
        <div className="bubble">
          {m.header && <div className="wa-header">{m.header}</div>}
          <div className="bubble-text"><WaText text={m.body} /></div>
          {m.footer && <div className="wa-footer">{m.footer}</div>}
        </div>
        {m.buttons?.map((b, i) => <div key={i} className="wa-button">{b || "…"}</div>)}
        {m.list && (
          <>
            <div className="wa-button">☰ {m.list.button}</div>
            <div className="wa-list" aria-label="Options shown when tapped">
              <span className="wa-list-head">When tapped, they see:</span>
              {m.list.rows.map((r, i) => (
                <div key={i} className="wa-row">
                  <span>{r.title || "…"}</span>
                  {r.description && <small>{r.description}</small>}
                </div>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
