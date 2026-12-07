import { useRef } from "react";
import { htmlToWhatsApp, wrapLines } from "../waFormat.js";
import AutoTextarea from "./AutoTextarea.jsx";

const WRAPS = [
  { marker: "*", label: <b>B</b>, title: "Bold (*text*)" },
  { marker: "_", label: <i>I</i>, title: "Italic (_text_)" },
  { marker: "~", label: <s>S</s>, title: "Strikethrough (~text~)" },
  { marker: "```", label: <code>{"</>"}</code>, title: "Monospace (```text```)" },
];
const PREFIXES = [
  { prefix: () => "- ", label: "•", title: "Bulleted list" },
  { prefix: (i) => `${i + 1}. `, label: "1.", title: "Numbered list" },
  { prefix: () => "> ", label: "❝", title: "Quote" },
];

/**
 * A textarea for text sent on WhatsApp: a toolbar that applies WhatsApp formatting to the selection, and
 * pasting from Word / Google Docs keeps bold, italic and strikethrough. onChange(text) gets the new text.
 * grow: grows with its content instead of scrolling. Other props go to the textarea.
 */
export default function WaTextarea({ value, onChange, grow = false, maxLength, ...props }) {
  const ref = useRef(null);

  const replace = (start, end, text, select) => {
    const next = (value.slice(0, start) + text + value.slice(end)).slice(0, maxLength || undefined);
    onChange(next);
    requestAnimationFrame(() => {
      const el = ref.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(...(select || [start + text.length, start + text.length]));
    });
  };

  const wrap = (marker) => {
    const { selectionStart: s, selectionEnd: e } = ref.current;
    if (s === e) return replace(s, e, marker + marker, [s + marker.length, s + marker.length]); // type inside
    const text = marker === "```" ? `${marker}${value.slice(s, e)}${marker}` : wrapLines(value.slice(s, e), marker);
    replace(s, e, text, [s, s + text.length]);
  };

  const prefixLines = (prefix) => {
    const el = ref.current;
    const start = value.lastIndexOf("\n", el.selectionStart - 1) + 1; // whole lines of the selection
    const endAt = value.indexOf("\n", el.selectionEnd);
    const end = endAt === -1 ? value.length : endAt;
    const text = value.slice(start, end).split("\n").map((line, i) => prefix(i) + line).join("\n");
    replace(start, end, text, [start, start + text.length]);
  };

  const onPaste = (e) => {
    const text = htmlToWhatsApp(e.clipboardData.getData("text/html"));
    if (text === null) return; // plain text: the browser pastes it as usual
    e.preventDefault();
    replace(e.target.selectionStart, e.target.selectionEnd, text);
  };

  const Field = grow ? AutoTextarea : "textarea";
  return (
    <div className="wa-textarea">
      <div className="wa-toolbar" role="toolbar" aria-label="WhatsApp formatting">
        {WRAPS.map((w) => (
          <button key={w.marker} type="button" className="btn small" title={w.title} aria-label={w.title} onMouseDown={(e) => e.preventDefault()} onClick={() => wrap(w.marker)}>
            {w.label}
          </button>
        ))}
        <span className="wa-toolbar-sep" />
        {PREFIXES.map((p) => (
          <button key={p.title} type="button" className="btn small" title={p.title} aria-label={p.title} onMouseDown={(e) => e.preventDefault()} onClick={() => prefixLines(p.prefix)}>
            {p.label}
          </button>
        ))}
        {maxLength && <span className="muted small wa-count">{value.length} / {maxLength}</span>}
      </div>
      <Field ref={ref} value={value} onChange={(e) => onChange(e.target.value)} onPaste={onPaste} maxLength={maxLength} {...props} />
    </div>
  );
}
