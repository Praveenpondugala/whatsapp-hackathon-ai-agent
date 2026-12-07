"""Question types, answer parsing and scoring, shared by the WhatsApp flow, the admin API and the leaderboard.

Types:
  poll  - single choice. Up to 3 short options arrive as buttons, otherwise as a list menu.
  multi - multiple answers. WhatsApp lists are single-select, so each tap on a row adds or removes that
          option and the last row (✅ Done) saves the picks. Participants can also reply with the numbers of
          every option that applies ("1, 3", "1 3", "1 and 3") or the option texts. Stored as the picked
          options in option order, joined with MULTI_SEP, so the same choice always has the same stored text.
  text  - a typed answer.
"""

import re

from .whatsapp import (
    BUTTON_TITLE_MAX,
    HEADER_MAX,
    INTERACTIVE_BODY_MAX,
    LIST_BODY_MAX,
    MAX_BUTTONS,
    MAX_ROWS,
    ROW_DESCRIPTION_MAX,
    ROW_TITLE_MAX,
)

MULTI_SEP = ", "
_SPLIT = re.compile(r"\s*(?:,|;|/|\n|&|\band\b|\+)\s*", re.IGNORECASE)


def norm(s: str) -> str:
    return " ".join(str(s).split()).lower()


def canonical_multi(options: list[str], picked: list[str]) -> str:
    """The picked options in the order they appear in the question, without duplicates."""
    wanted = {norm(p) for p in picked}
    return MULTI_SEP.join(o for o in options if norm(o) in wanted)


def parse_multi(text: str, options: list[str]) -> list[str] | None:
    """Options a typed reply picks, in option order, or None if any part of it isn't a valid choice."""
    text = (text or "").strip()
    if not text or not options:
        return None
    by_text = {norm(o): o for o in options}
    if norm(text) in by_text:  # the whole reply is one option's text (which may itself contain a comma)
        return [by_text[norm(text)]]
    picked: set[int] = set()
    for part in (p for p in _SPLIT.split(text) if p.strip()):
        tokens = part.split()
        if all(t.rstrip(".)").isdigit() for t in tokens):  # "1", "1 3", "2."
            for t in tokens:
                n = int(t.rstrip(".)"))
                if not 1 <= n <= len(options):
                    return None
                picked.add(n - 1)
        elif norm(part) in by_text:
            picked.add(options.index(by_text[norm(part)]))
        else:
            return None
    return [options[i] for i in sorted(picked)] or None


# ---------- how questions and replies look on WhatsApp ----------
# WhatsApp's length limits live in whatsapp.py.

OPTION_MAX = 200  # longest option we accept (a numbered text message has room for 10 of these)
LIST_OPTION_MAX = ROW_DESCRIPTION_MAX  # longest option a list row can show in full (as its description)
QUESTION_MAX = 3000  # longest question: with the title and 10 numbered options it still fits one text message
DONE = "done"  # option index of the multiple-answer list's last row: save the picks
MULTI_LIST_MAX = MAX_ROWS - 1  # options a multiple-answer list can hold (one row is Done)
_KEYCAPS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _example(options: list[str]) -> str:
    return "1, 3" if len(options) >= 3 else "1, 2"


def _numbered(options: list[str]) -> list[str]:
    return [f"{_KEYCAPS[i]}  {o}" for i, o in enumerate(options)]


def choice_options(q: dict) -> list[str]:
    return [o for o in (q.get("options") or []) if str(o).strip()][:MAX_ROWS]


def parse_single(text: str, options: list[str]) -> str | None:
    """The one option a typed reply picks ("2" or the option's text), or None."""
    picked = parse_multi(text, options)
    return picked[0] if picked and len(picked) == 1 else None


def _choice_list(header: str, body: str, options: list[str], qid: str, button: str, footer: str,
                 how: str = "", done_row: bool = False) -> dict | None:
    """A list menu of the options, or None if the message would be too long for one. An option too long for a
    row is shown in full: in the row's description, or numbered in the body when even that is too short."""
    numbered = any(len(o) > LIST_OPTION_MAX for o in options)
    if numbered:
        body += "\n\n" + "\n".join(_numbered(options))
    if how:
        body += f"\n\n{how}"
    if len(body) > LIST_BODY_MAX:
        return None
    rows = []
    for i, o in enumerate(options):
        title = f"{i + 1}. {o}" if numbered else o
        rows.append({"id": f"{qid}|{i}", "title": _clip(title, ROW_TITLE_MAX),
                     **({"description": _clip(o, LIST_OPTION_MAX)} if len(title) > ROW_TITLE_MAX else {})})
    if done_row:
        rows.append({"id": f"{qid}|{DONE}", "title": "✅ Done", "description": "Save my choices"})
    return {"type": "list", "header": header, "text": body, "footer": footer, "button": button, "rows": rows}


def question_message(title: str, number: int, total: int, q: dict, qid: str) -> dict:
    """The WhatsApp message for one question of a set:

        <set title>                       (header on buttons / lists, bold first line on text)
        Question 2 of 5 · Select all that apply
        The question
        options / how to answer

    Single choice: buttons when there are at most 3 options and each fits on a button, otherwise a list.
    Multiple answers: a list where each tap adds or removes an option and ✅ Done saves them (up to
    MULTI_LIST_MAX options). Typed answers, and anything too long for a list, are text messages."""
    qtype = q.get("type", "poll")
    options = choice_options(q)
    progress = f"Question {number} of {total}"
    if qtype == "multi":
        progress += " · Select all that apply"
    question = q["text"].strip()  # sent as typed: the admin formats it (formatting.normalize fixes the markers)
    header = _clip(title.strip(), HEADER_MAX)
    body = f"_{progress}_\n\n{question}"

    if qtype == "poll" and options:
        if (len(options) <= MAX_BUTTONS and all(len(o) <= BUTTON_TITLE_MAX for o in options)
                and len(body) <= INTERACTIVE_BODY_MAX):
            return {"type": "buttons", "header": header, "text": body, "footer": "Tap one of the buttons below to answer",
                    "buttons": [{"id": f"{qid}|{i}", "title": o} for i, o in enumerate(options)]}
        if msg := _choice_list(header, body, options, qid, "Choose an answer", "Tap “Choose an answer” and pick one"):
            return msg
    if qtype == "multi" and 0 < len(options) <= MULTI_LIST_MAX:
        how = (f"Tap *Choose answers* and pick an option. Open the list again for each one you add, then tap *✅ Done*. "
               f"Or reply with the numbers, e.g. *{_example(options)}*")
        if msg := _choice_list(header, body, options, qid, "Choose answers", "Tap ✅ Done when you have picked all",
                               how, done_row=True):
            return msg

    lines = [f"*{title.strip()}*"] if title.strip() else []
    lines += [f"_{progress}_", "", question, ""]
    if qtype == "multi":
        lines += _numbered(options)
        lines += ["", f"↩️ Reply with the numbers of your choices, e.g. *{_example(options)}*"]
    elif qtype == "poll" and options:
        lines += _numbered(options)
        lines += ["", "↩️ Reply with the number of your choice, e.g. *2*"]
    else:
        lines += ["✍️ Type your answer and send it as a message."]
    return {"type": "text", "text": "\n".join(lines)}


def multi_selected(picked: list[str]) -> str:
    """After a tap on a multiple-answer list: what is picked so far."""
    if not picked:
        return "Nothing picked yet. Open the list and tap an option, then tap *✅ Done*."
    return f"☑️ *Picked so far:* {MULTI_SEP.join(picked)}\nOpen the list to add or remove an option, then tap *✅ Done*."


def already_answered() -> str:
    return "✅ You've already answered this question."


def multi_saved(chosen: str) -> str:
    return f"✅ *Answer saved:* {chosen}"


def multi_retry(options: list[str]) -> str:
    return (
        "⚠️ Sorry, that isn't a valid choice.\n\n"
        f"Please reply with the numbers of your choices, from 1 to {len(options)}, separated by commas. "
        f"For example: *{_example(options)}*"
    )


def single_retry(options: list[str]) -> str:
    return (
        "⚠️ Sorry, that isn't a valid choice.\n\n"
        f"Please reply with the number of *one* option, from 1 to {len(options)}. For example: *2*"
    )


def set_complete(title: str) -> str:
    name = f" *{title.strip()}*" if title.strip() else ""
    return f"🎉 *All done!* Thank you for answering{name}. Your answers have been saved."


def waiting_for_next() -> str:
    return "✅ *Answer saved.* The next question will be sent to you shortly."


def is_correct(question: dict, answer: str) -> bool | None:
    """True / False for a scored question, None when the question has no correct answer set."""
    correct = [c for c in question.get("correct") or [] if str(c).strip()]
    if not correct:
        return None
    if question.get("type") == "multi":
        return norm(answer) == norm(canonical_multi(question.get("options") or [], correct))
    return norm(answer) in {norm(c) for c in correct}


def normalize_admin_answer(question: dict, value) -> str | None:
    """An answer an admin entered for a participant, checked against the question. None = invalid."""
    qtype = question.get("type", "poll")
    options = question.get("options") or []
    if qtype == "multi":
        picked = value if isinstance(value, list) else parse_multi(str(value), options)
        if not picked or any(norm(p) not in {norm(o) for o in options} for p in picked):
            return None
        return canonical_multi(options, picked)
    value = str(value if not isinstance(value, list) else (value[0] if value else "")).strip()
    if not value:
        return None
    if qtype == "poll":
        match = next((o for o in options if norm(o) == norm(value)), None)
        return match
    return value[:1000]
