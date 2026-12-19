// File downloads: CSV built in the browser (Responses page) and files sent by the server.

/**
 * One quoted CSV cell. Text from participants (names, answers) that starts with = + - @ or a tab / CR is
 * prefixed with ' so Excel and Sheets show it as text instead of running it as a formula
 * (e.g. a "name" like =HYPERLINK(...) that sends other rows to a website). Mirrors backend csv_safe().
 */
export function csvCell(value) {
  let s = String(value ?? "");
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return `"${s.replace(/"/g, '""')}"`;
}

/** Download rows (arrays of cell values; an empty array is a blank line) as a UTF-8 CSV file. */
export function downloadCsv(filename, rows) {
  const text = rows.map((r) => r.map(csvCell).join(",")).join("\r\n");
  // BOM so Excel reads names with accents / emoji as UTF-8.
  saveFile(new Blob(["﻿" + text], { type: "text/csv;charset=utf-8" }), filename);
}

/** Save a Blob to the user's downloads folder as filename. */
export function saveFile(blob, filename) {
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: filename });
  document.body.appendChild(a); // Firefox ignores clicks on detached links
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000); // revoking at once can cancel the download
}
