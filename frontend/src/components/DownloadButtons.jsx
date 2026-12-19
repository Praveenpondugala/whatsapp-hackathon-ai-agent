import { useState } from "react";
import { AuthError } from "../api.js";
import { saveFile } from "../csv.js";
import { useToast } from "../ui.jsx";

const FORMATS = [
  ["xlsx", "Excel"],
  ["pdf", "PDF"],
  ["csv", "CSV"],
];

/** "Download: Excel · PDF · CSV" buttons. fetchFile(format) resolves to { blob, filename } from the server. */
export default function DownloadButtons({ fetchFile, disabled, onLogout }) {
  const toast = useToast();
  const [busy, setBusy] = useState(null); // format being prepared

  const download = async (format) => {
    setBusy(format);
    try {
      const { blob, filename } = await fetchFile(format);
      saveFile(blob, filename);
    } catch (err) {
      if (err instanceof AuthError) onLogout?.();
      else toast.error(err.message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <span className="download-group" role="group" aria-label="Download">
      <span className="muted small">Download</span>
      {FORMATS.map(([format, label]) => (
        <button key={format} className="btn small" onClick={() => download(format)} disabled={disabled || !!busy}>
          {busy === format ? "Preparing…" : `⬇ ${label}`}
        </button>
      ))}
    </span>
  );
}
