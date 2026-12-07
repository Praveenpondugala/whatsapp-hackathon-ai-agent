import { normalize, SPAN, splitCode } from "../waFormat.js";

const TAGS = { "*": "b", _: "i", "~": "s" };

/** *bold*, _italic_ and ~strike~ (nested too), with WhatsApp's rules: markers must hug the text. */
function spans(text, key) {
  const m = SPAN.exec(text);
  if (!m) return text;
  const Tag = TAGS[m[1]];
  return [
    text.slice(0, m.index),
    <Tag key={`${key}t`}>{spans(m[2], `${key}i`)}</Tag>,
    spans(text.slice(m.index + m[0].length), `${key}r`),
  ];
}

/** One stretch of text outside code: "> " lines are quotes. */
function lines(text, key) {
  return text.split("\n").map((line, i) => [
    i > 0 && "\n",
    line.startsWith("> ") ? <span key={`${key}q${i}`} className="wa-quote">{spans(line.slice(2), `${key}${i}`)}</span> : spans(line, `${key}${i}`),
  ]);
}

/** Renders text the way WhatsApp shows it (after the same fixes the backend applies before sending). */
export default function WaText({ text }) {
  return splitCode(normalize(String(text ?? ""))).map((part, i) => {
    if (i % 2 === 0) return lines(part, i);
    return part.startsWith("```")
      ? <code key={i} className="wa-mono">{part.slice(3, -3)}</code>
      : <code key={i} className="wa-code">{part.slice(1, -1)}</code>;
  });
}
