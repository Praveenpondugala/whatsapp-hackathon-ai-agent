// WhatsApp text formatting, mirroring backend/app/formatting.py (what is sent is what the preview shows).
// WhatsApp formats *bold*, _italic_, ~strike~, ```monospace``` and `code` only when the markers hug the text
// and aren't glued to letters outside. normalize() fixes Markdown doubles (**bold**) and padded markers
// (* bold *) outside code; plain() removes markers (headers, footers, buttons and list rows show plain text).

const CODE = /(```[\s\S]*?```|`[^`\n]+`)/;
const DOUBLE = /(?<![\p{L}\p{N}_])(\*\*|~~)(?=\S)([^\n]+?)(?<=\S)\1(?![\p{L}\p{N}_])/gu;
const PADDED = /(?<![\p{L}\p{N}_*~])([*~])[ \t]*([^*~\n]*?\p{L}[^*~\n]*?)[ \t]*\1(?![\p{L}\p{N}_*~])/gu;
export const SPAN = /(?<![\p{L}\p{N}_])([*_~])(?=\S)([^\n]*?\S)\1(?![\p{L}\p{N}_])/u; // one formatted span

const outsideCode = (text, fix) => text.split(CODE).map((part, i) => (i % 2 ? part : fix(part))).join("");

const fix = (text) => text.replace(DOUBLE, (_, m, inner) => `${m[0]}${inner}${m[0]}`).replace(PADDED, "$1$2$1");

export const normalize = (text) => (text ? outsideCode(String(text), fix) : text || "");

const unmark = (text) => {
  const all = new RegExp(SPAN.source, "gu");
  let prev;
  while (prev !== text) [prev, text] = [text, text.replace(all, "$2")]; // nested (*_both_*) takes several passes
  return text;
};

export const plain = (text) =>
  text ? normalize(text).split(CODE).map((part, i) => (i % 2 ? part.replace(/^`+|`+$/g, "") : unmark(part))).join("") : text || "";

export const splitCode = (text) => text.split(CODE);

/** Wrap each line of `text` in a marker, keeping the surrounding spaces outside it (WhatsApp needs them to hug). */
export function wrapLines(text, marker) {
  return text
    .split("\n")
    .map((line) => {
      const [, lead, core, trail] = line.match(/^(\s*)([\s\S]*?)(\s*)$/);
      return core ? `${lead}${marker}${core}${marker}${trail}` : line;
    })
    .join("\n");
}

const RICH = /<(b|strong|i|em|s|strike|del|code)\b|font-weight|font-style|line-through/i;
const BLOCKS = new Set(["p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "ul", "ol", "blockquote", "pre"]);
const SKIP = new Set(["style", "script", "head", "title", "meta"]);

/** Pasted rich text (Word, Google Docs, web pages) as WhatsApp formatting, or null when it has no formatting. */
export function htmlToWhatsApp(html) {
  if (!html || !RICH.test(html)) return null;
  const doc = new DOMParser().parseFromString(html, "text/html");
  const walk = (node) => {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent.replace(/\s*\n\s*/g, " ");
    if (node.nodeType !== Node.ELEMENT_NODE) return "";
    const tag = node.tagName.toLowerCase();
    if (tag === "br") return "\n";
    if (SKIP.has(tag)) return "";
    let inner = [...node.childNodes].map(walk).join("");
    const st = node.style;
    const weight = st.fontWeight;
    const bold = (["b", "strong"].includes(tag) && !["normal", "400"].includes(weight)) || weight === "bold" || Number(weight) >= 600;
    if (["code", "kbd", "tt"].includes(tag)) inner = wrapLines(inner, "`");
    if (["s", "strike", "del"].includes(tag) || st.textDecoration.includes("line-through")) inner = wrapLines(inner, "~");
    if (["i", "em"].includes(tag) || st.fontStyle === "italic") inner = wrapLines(inner, "_");
    if (bold) inner = wrapLines(inner, "*");
    if (tag === "li") {
      const ordered = node.parentElement?.tagName === "OL";
      return `${ordered ? `${[...node.parentElement.children].indexOf(node) + 1}. ` : "- "}${inner.trim()}\n`;
    }
    return BLOCKS.has(tag) ? `${inner.replace(/\n+$/, "")}\n` : inner;
  };
  return walk(doc.body).replace(/ /g, " ").replace(/\n{3,}/g, "\n\n").trim();
}
