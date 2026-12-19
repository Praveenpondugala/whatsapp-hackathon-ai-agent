"""Downloads of a dashboard table (Registered Candidates, Teams) as CSV, Excel or PDF."""

import csv
import io
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from fastapi import Response
from fpdf import FPDF
from fpdf.fonts import FontFace
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

FORMATS = ("csv", "xlsx", "pdf")
FORMAT_PATTERN = f"^({'|'.join(FORMATS)})$"
MEDIA_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
# The browser's Date.getTimezoneOffset() (minutes behind UTC) is in this range.
TZ_OFFSET_MAX = 14 * 60

HEADER_FILL = "17325A"  # dashboard navy
XLSX_COL_WIDTH_MAX = 60
PDF_FONT_SIZE = 8
PDF_COL_CHARS_MAX = 40  # a long answer wraps instead of taking the whole page width
# Unicode font (the backend image installs fonts-dejavu-core); without it the PDF falls back to Helvetica.
PDF_FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
PDF_FONT, PDF_FONT_BOLD = PDF_FONT_DIR / "DejaVuSans.ttf", PDF_FONT_DIR / "DejaVuSans-Bold.ttf"
# Control characters Excel files may not contain.
_XLSX_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

Cell = str | int | float | None


def csv_safe(value) -> str:
    """Stop spreadsheet apps from running participant-supplied text as a formula."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def local_time(dt: datetime | None, tz_offset: int) -> str:
    """dt in the viewer's time zone (tz_offset as from Date.getTimezoneOffset()), e.g. '2026-12-08 14:05'."""
    if dt is None:
        return ""
    if dt.tzinfo is None:  # SQLite returns naive datetimes
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(timezone(timedelta(minutes=-tz_offset))).strftime("%Y-%m-%d %H:%M")


def _text(value: Cell) -> str:
    return "" if value is None else str(value)


def _csv(headers: Sequence[str], rows: Sequence[Sequence[Cell]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows([csv_safe(v) for v in row] for row in rows)
    return ("\ufeff" + buf.getvalue()).encode()  # BOM: Excel then reads the file as UTF-8


def _xlsx(title: str, headers: Sequence[str], rows: Sequence[Sequence[Cell]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\[\]:*?/\\]", "", title)[:31] or "Sheet1"
    ws.append(list(headers))
    for row in rows:
        ws.append([_XLSX_ILLEGAL.sub("", v) if isinstance(v, str) else v for v in row])
    for cells in ws.iter_rows(min_row=2):
        for c in cells:
            if isinstance(c.value, str):
                c.data_type = "s"  # text starting with "=" stays text instead of becoming a formula
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=HEADER_FILL)
        c.alignment = Alignment(vertical="center")
    for i, header in enumerate(headers):
        longest = max([len(header)] + [len(_text(r[i])) for r in rows])
        ws.column_dimensions[ws.cell(1, i + 1).column_letter].width = min(longest + 2, XLSX_COL_WIDTH_MAX)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _Pdf(FPDF):
    def footer(self):
        self.set_y(-10)
        self.set_font(size=PDF_FONT_SIZE - 1)
        self.set_text_color(120)
        self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="C")


def _pdf(title: str, subtitle: str, headers: Sequence[str], rows: Sequence[Sequence[Cell]]) -> bytes:
    pdf = _Pdf(orientation="landscape", format="A4")
    pdf.set_margins(10, 10, 10)
    pdf.set_auto_page_break(True, margin=14)
    family, plain = "helvetica", True
    if PDF_FONT.exists() and PDF_FONT_BOLD.exists():
        pdf.add_font("body", "", str(PDF_FONT))
        pdf.add_font("body", "B", str(PDF_FONT_BOLD))
        family, plain = "body", False

    def text(value: Cell) -> str:
        s = _text(value)
        return s.encode("latin-1", "replace").decode("latin-1") if plain else s  # Helvetica has no other characters

    pdf.add_page()
    pdf.set_font(family, "B", 14)
    pdf.cell(0, 8, text(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, "", PDF_FONT_SIZE + 1)
    pdf.set_text_color(100)
    pdf.cell(0, 6, text(subtitle), new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0)
    pdf.ln(2)

    pdf.set_font(family, "", PDF_FONT_SIZE)
    widths = [
        min(max([len(h)] + [len(_text(r[i])) for r in rows]), PDF_COL_CHARS_MAX) + 2 for i, h in enumerate(headers)
    ]
    heading = FontFace(emphasis="BOLD", color=255, fill_color=(0x17, 0x32, 0x5A))
    with pdf.table(col_widths=widths, headings_style=heading, line_height=4.5, padding=1,
                   cell_fill_color=245, cell_fill_mode="ROWS") as table:
        table.row([text(h) for h in headers])
        for row in rows:
            table.row([text(v) for v in row])
    return bytes(pdf.output())


def table_response(fmt: str, filename: str, title: str, subtitle: str,
                   headers: Sequence[str], rows: Sequence[Sequence[Cell]]) -> Response:
    """The table as a file download. filename has no extension; fmt is one of FORMATS."""
    if fmt == "xlsx":
        body = _xlsx(title, headers, rows)
    elif fmt == "pdf":
        body = _pdf(title, subtitle, headers, rows)
    else:
        body = _csv(headers, rows)
    return Response(body, media_type=MEDIA_TYPES[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{filename}.{fmt}"'})
