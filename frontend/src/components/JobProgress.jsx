import { isRunning } from "../jobs.js";

/** A broadcast job's progress bar while it runs, then its counts. */
export default function JobProgress({ job }) {
  if (!job) return null;
  const pct = job.total ? Math.round((100 * job.done) / job.total) : 100;
  return (
    <div className="callout job-progress" role="status" aria-live="polite">
      <div className="job-progress-head">
        <span>{isRunning(job) ? "Sending…" : "Sent"} {job.label}</span>
        <span className="muted small">{job.done} / {job.total}</span>
      </div>
      <div className="bar" aria-hidden><div className="bar-fill" style={{ width: `${pct}%` }} /></div>
      {!isRunning(job) && (
        <div className="job-progress-counts small">
          <span>✅ Sent: <b>{job.sent ?? 0}</b></span>
          {job.via_template > 0 && <span>📨 Via template: <b>{job.via_template}</b></span>}
          {job.outside_window > 0 && <span>⚠️ Outside 24 h: <b>{job.outside_window}</b></span>}
          <span>❌ Failed: <b>{job.failed ?? 0}</b></span>
          {job.unconfirmed > 0 && <span>❔ May have arrived (server restarted): <b>{job.unconfirmed}</b></span>}
          {job.error && <span className="field-error">{job.error}</span>}
        </div>
      )}
    </div>
  );
}
