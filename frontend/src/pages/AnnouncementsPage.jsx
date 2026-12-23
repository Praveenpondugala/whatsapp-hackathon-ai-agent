import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { TEXT_MAX } from "../answers.js";
import { fmtDate } from "../store.js";
import { useConfirm, useJobFollower, useRunner } from "../ui.jsx";
import AudiencePicker, { ALL } from "../components/AudiencePicker.jsx";
import JobProgress from "../components/JobProgress.jsx";
import WaText from "../components/WaText.jsx";
import WaTextarea from "../components/WaTextarea.jsx";
import { isRunning, jobOutcome } from "../jobs.js";

/** Send a WhatsApp message to everyone or to chosen candidates, and see earlier announcements. */
export default function AnnouncementsPage({ onLogout }) {
  const run = useRunner(onLogout);
  const confirm = useConfirm();
  const [text, setText] = useState("");
  const [audience, setAudience] = useState(ALL);
  const { job, follow } = useJobFollower();
  const [history, setHistory] = useState(null);

  const load = useCallback(() => run(api.announcements).then((h) => h && setHistory(h)), [run]);
  useEffect(() => {
    load();
  }, [load]);

  const sending = isRunning(job);
  const body = text.trim();

  const send = async () => {
    const reach = await run(() => api.audienceCount(audience));
    if (!reach) return;
    const ok = await confirm({
      title: "Send announcement?",
      message: `It will be sent on WhatsApp to ${reach.count} registered candidate${reach.count === 1 ? "" : "s"} (${reach.label}).`,
      confirmLabel: "Send",
    });
    if (!ok) return;
    const started = await run(() => api.sendAnnouncement(body, audience));
    if (!started) return;
    if (await follow(started)) setText("");
    load();
  };

  return (
    <div className="page">
      <div className="page-head">
        <h2>Announcements</h2>
        <span className="muted small">Message everyone, a few candidates or chosen teams on WhatsApp</span>
      </div>

      <div className="stack">
        <section className="card">
          <h3>New announcement</h3>
          <div className="dash-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
            <div className="stack">
              <div className="field">
                Message
                <WaTextarea className="live-message" value={text} onChange={setText} maxLength={TEXT_MAX} aria-label="Message"
                  placeholder="e.g. *Lunch is served* in Hall B 🍕" disabled={sending} />
              </div>
              <AudiencePicker value={audience} onChange={setAudience} announcement />
              <div>
                <button className="btn primary" disabled={!body || sending} onClick={send}>📣 Send announcement</button>
              </div>
            </div>
            <div className="q-preview">
              <span className="q-preview-label">WhatsApp preview</span>
              <div className="wa-preview">
                <div className="bubble"><div className="bubble-text"><WaText text={body || "Your message appears here."} /></div></div>
              </div>
            </div>
          </div>
          <JobProgress job={job} />
        </section>

        <section className="card">
          <h3>Sent</h3>
          {!history ? (
            <p className="muted">Loading…</p>
          ) : !history.length ? (
            <p className="muted">No announcements yet.</p>
          ) : (
            <ul className="announcement-list">
              {history.map((a) => (
                <li key={a.id}>
                  <div className="announcement-meta muted small">
                    <span>{fmtDate(a.created_at)}</span>
                    {a.job && <span>{isRunning(a.job) ? `Sending ${a.job.done} / ${a.job.total}` : jobOutcome(a.job).text}</span>}
                  </div>
                  <div className="bubble-text"><WaText text={a.text} /></div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
