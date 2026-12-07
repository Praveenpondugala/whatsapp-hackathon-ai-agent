"""WhatsApp text formatting: make what admins type render on WhatsApp, and strip it where WhatsApp can't render it.

WhatsApp formats *bold*, _italic_, ~strikethrough~, ```monospace``` and `inline code` only when the markers hug
the text (`*bold*`, not `* bold *`) and aren't glued to letters outside (`a*b*c` stays plain). Admins often type
Markdown (`**bold**`) or pad the markers with spaces, which then arrive as literal asterisks. normalize() fixes
those (outside code); plain() removes markers for headers, footers, buttons and list rows, which show plain text.
frontend/src/waFormat.js mirrors this so the dashboard preview matches what is sent.
"""

import re

_CODE = re.compile(r"(```[\s\S]*?```|`[^`\n]+`)")  # left exactly as typed
# Markdown doubles: **bold** -> *bold*, ~~strike~~ -> ~strike~ (not __, which appears in code like __init__).
_DOUBLE = re.compile(r"(?<!\w)(\*\*|~~)(?=\S)([^\n]+?)(?<=\S)\1(?!\w)")
# Padded markers: "* bold *" -> "*bold*" (only around words, so "5 * 3 * 2" stays as it is).
_PADDED = re.compile(r"(?<![\w*~])([*~])[ \t]*([^*~\n]*?[^\W\d_][^*~\n]*?)[ \t]*\1(?![\w*~])")
_SPAN = re.compile(r"(?<!\w)([*_~])(?=\S)([^\n]*?\S)\1(?!\w)")  # one formatted span


def _outside_code(text: str, fix) -> str:
    return "".join(part if i % 2 else fix(part) for i, part in enumerate(_CODE.split(text)))


def _fix(text: str) -> str:
    text = _DOUBLE.sub(lambda m: f"{m[1][0]}{m[2]}{m[1][0]}", text)
    return _PADDED.sub(r"\1\2\1", text)


def normalize(text: str) -> str:
    """Formatting as WhatsApp renders it: Markdown doubles and padded markers fixed, code untouched."""
    return _outside_code(text, _fix) if text else text


def _unmark(text: str) -> str:
    prev = None
    while prev != text:  # nested formatting (*_both_*) takes more than one pass
        prev, text = text, _SPAN.sub(r"\2", text)
    return text


def plain(text: str) -> str:
    """The text without formatting markers, for places WhatsApp shows as plain text."""
    if not text:
        return text
    parts = _CODE.split(normalize(text))
    return "".join(part.strip("`") if i % 2 else _unmark(part) for i, part in enumerate(parts))
