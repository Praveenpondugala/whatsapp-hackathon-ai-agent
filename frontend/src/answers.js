// Question types and helpers shared by the editor, the responses views and the admin answer form.
// Mirrors backend/app/answers.py.
import { plain } from "./waFormat.js";

export const QUESTION_TYPES = {
  poll: {
    label: "Single choice",
    short: "Single choice",
    hint: "Candidates pick one option by tapping it.",
  },
  multi: {
    label: "Multiple answers",
    short: "Multiple answers",
    hint: "Candidates tap each option that applies, then ✅ Done (or reply with the numbers, e.g. 1, 3).",
  },
  text: { label: "Text answer", short: "Text answer", hint: "Candidates type their answer in their own words." },
};

// WhatsApp limits (mirrors backend/app/whatsapp.py and answers.py)
export const TEXT_MAX = 4096; // a WhatsApp text message (announcements)
export const QUESTION_MAX = 3000; // longest question (backend answers.QUESTION_MAX)
export const OPTION_MAX = 200; // longest option accepted
export const LIST_OPTION_MAX = 72; // longest option a WhatsApp list row shows in full
const INTERACTIVE_BODY_MAX = 1024;
const LIST_BODY_MAX = 4096;
const HEADER_MAX = 60;
const BUTTON_TITLE_MAX = 20;
const ROW_TITLE_MAX = 24;
const MAX_BUTTONS = 3;
const MAX_ROWS = 10;
const MULTI_LIST_MAX = MAX_ROWS - 1; // one row of a multiple-answer list is ✅ Done
const KEYCAPS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"];
const clip = (s, n) => (s.length <= n ? s : s.slice(0, n - 1).trimEnd() + "…");
const example = (options) => (options.length >= 3 ? "1, 3" : "1, 2");
const numbered = (options) => options.map((o, i) => `${KEYCAPS[i]}  ${o}`);

const choiceOptions = (q) => (q.options || []).map((o) => o.trim()).filter(Boolean).slice(0, MAX_ROWS);

/** A list menu of the options (answers._choice_list), or null when the message would be too long for one. */
function choiceList(header, body, options, button, footer, how = "", doneRow = false) {
  const isNumbered = options.some((o) => o.length > LIST_OPTION_MAX);
  if (isNumbered) body += `\n\n${numbered(options).join("\n")}`;
  if (how) body += `\n\n${how}`;
  if (body.length > LIST_BODY_MAX) return null;
  const rows = options.map((o, i) => {
    const title = isNumbered ? `${i + 1}. ${o}` : o;
    return { title: clip(plain(title), ROW_TITLE_MAX), description: title.length > ROW_TITLE_MAX ? clip(plain(o), LIST_OPTION_MAX) : "" };
  });
  if (doneRow) rows.push({ title: "✅ Done", description: "Save my choices" });
  return { kind: "list", header, body, footer, buttons: null, list: { button, rows } };
}

/**
 * How a question looks on WhatsApp, the same way the backend builds it (answers.question_message):
 * { kind: "buttons" | "list" | "text", header, body, footer, buttons: [..] | null, list: { button, rows } | null }
 */
export function whatsappMessage(title, number, total, q) {
  const options = choiceOptions(q);
  const t = (title || "").trim();
  let progress = `Question ${number} of ${total}`;
  if (q.type === "multi") progress += " · Select all that apply";
  const question = (q.text || "").trim() || "Your question";
  const header = clip(plain(t), HEADER_MAX);
  const body = `_${progress}_\n\n${question}`;

  if (q.type === "poll" && options.length) {
    if (options.length <= MAX_BUTTONS && options.every((o) => o.length <= BUTTON_TITLE_MAX) && body.length <= INTERACTIVE_BODY_MAX)
      return { kind: "buttons", header, body, footer: "Tap one of the buttons below to answer", buttons: options.map(plain), list: null };
    const list = choiceList(header, body, options, "Choose an answer", "Tap “Choose an answer” and pick one");
    if (list) return list;
  }
  if (q.type === "multi" && options.length && options.length <= MULTI_LIST_MAX) {
    const how = `Tap *Choose answers* and pick an option. Open the list again for each one you add, then tap *✅ Done*. Or reply with the numbers, e.g. *${example(options)}*`;
    const list = choiceList(header, body, options, "Choose answers", "Tap ✅ Done when you have picked all", how, true);
    if (list) return list;
  }
  const lines = t ? [`*${t}*`] : [];
  lines.push(`_${progress}_`, "", question, "");
  if (q.type === "multi") lines.push(...numbered(options), "", `↩️ Reply with the numbers of your choices, e.g. *${example(options)}*`);
  else if (q.type === "poll" && options.length) lines.push(...numbered(options), "", "↩️ Reply with the number of your choice, e.g. *2*");
  else lines.push("✍️ Type your answer and send it as a message.");
  return { kind: "text", header: "", body: lines.join("\n"), footer: "", buttons: null, list: null };
}

/** One line for the editor: how candidates will answer this question on WhatsApp. */
export function deliveryNote(q) {
  const { kind } = whatsappMessage("", 1, 1, q);
  if (q.type === "text") return "Arrives as a message: candidates type their answer.";
  if (kind === "buttons") return "Arrives with a button for each option: candidates tap one.";
  if (kind === "list" && q.type === "multi") return "Arrives as a menu: candidates tap each option that applies, then ✅ Done.";
  if (kind === "list") {
    const long = choiceOptions(q).some((o) => o.length > LIST_OPTION_MAX);
    return `Arrives as a menu: candidates tap one option.${long ? " Long options are shown in full, numbered, above the menu." : ""}`;
  }
  return q.type === "multi" && choiceOptions(q).length > MULTI_LIST_MAX
    ? `More than ${MULTI_LIST_MAX} options don't fit a WhatsApp menu, so candidates reply with the numbers of their choices.`
    : "Too long for a WhatsApp menu, so candidates reply with the number of their choice.";
}

export const MULTI_SEP = ", ";

export const hasOptions = (q) => q.type === "poll" || q.type === "multi";

/**
 * The options a stored multi answer picked. Answers are stored as the picked options in option order,
 * joined with ", ": walk the options in order so an option that itself contains a comma still matches.
 */
export function splitMulti(answer, options) {
  const text = String(answer ?? "");
  const picked = [];
  let pos = 0;
  for (const o of options) {
    if (!text.startsWith(o, pos)) continue;
    const end = pos + o.length;
    if (end === text.length || text.startsWith(MULTI_SEP, end)) {
      picked.push(o);
      pos = end === text.length ? end : end + MULTI_SEP.length;
    }
  }
  return pos === text.length ? picked : []; // anything left over: not a clean match
}

/** Does this answer select option `o`? Works for single choice and multiple answers. */
export const picks = (q, answer, o) => (q.type === "multi" ? splitMulti(answer, q.options).includes(o) : answer === o);
