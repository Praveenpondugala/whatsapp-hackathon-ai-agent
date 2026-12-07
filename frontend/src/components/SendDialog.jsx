import { useCallback, useEffect, useRef, useState } from "react";
import AudiencePicker, { ALL } from "./AudiencePicker.jsx";

/** Confirm a send and choose its audience. onClose(audience) to send, onClose(null) to cancel. */
function SendDialog({ title, message, confirmLabel, fixedSetId, defaultAudience, onClose }) {
  const [audience, setAudience] = useState(defaultAudience || ALL);
  const okRef = useRef(null);

  useEffect(() => {
    const prev = document.activeElement;
    okRef.current?.focus();
    const onKey = (e) => e.key === "Escape" && onClose(null);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prev?.focus?.();
    };
  }, [onClose]);

  const submit = (e) => {
    e.preventDefault();
    onClose(audience);
  };

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose(null)}>
      <form className="card modal" role="dialog" aria-modal="true" aria-labelledby="send-title" onSubmit={submit}>
        <h3 id="send-title">{title}</h3>
        {message && <p className="muted">{message}</p>}
        <AudiencePicker value={audience} onChange={setAudience} fixedSetId={fixedSetId} />
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={() => onClose(null)}>Cancel</button>
          <button ref={okRef} className="btn primary">{confirmLabel}</button>
        </div>
      </form>
    </div>
  );
}

/**
 * const [dialog, askAudience] = useSendDialog();  render {dialog};
 * const audience = await askAudience({ title, message, confirmLabel, fixedSetId, defaultAudience }); // null = cancelled
 */
export default function useSendDialog() {
  const [opts, setOpts] = useState(null);
  const resolveRef = useRef(null);
  const ask = useCallback((o) => new Promise((resolve) => {
    resolveRef.current = resolve;
    setOpts(o);
  }), []);
  const close = useCallback((audience) => {
    resolveRef.current?.(audience);
    resolveRef.current = null;
    setOpts(null);
  }, []);
  return [opts ? <SendDialog {...opts} onClose={close} /> : null, ask];
}
