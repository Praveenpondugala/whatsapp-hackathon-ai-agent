// Broadcast jobs: sends to many candidates run in the background on the server (backend/app/jobs.py).
import { api } from "./api.js";

const POLL_MS = 1000;
export const isRunning = (job) => job?.status === "running";

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

/** Poll a job until it finishes; onUpdate(job) after every check (progress bars). Resolves with the final job. */
export async function waitForJob(job, onUpdate) {
  let current = job;
  onUpdate?.(current);
  while (isRunning(current)) {
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    current = await api.job(current.id);
    onUpdate?.(current);
  }
  return current;
}

/** What happened, for a toast: { ok, text }. */
export function jobOutcome(job) {
  if (job.status === "failed") return { ok: false, text: `Sending stopped with an error: ${job.error}` };
  if (job.status === "interrupted") return { ok: false, text: job.error };
  if (!job.total) return { ok: false, text: "There was nobody to send to." };
  const parts = [`Sent on WhatsApp to ${job.sent} of ${plural(job.total, "candidate")}${job.failed ? ` (${job.failed} failed)` : ""}.`];
  if (job.via_template) parts.push(`${job.via_template} hadn't messaged in 24 hours: they got the reminder template and get the message when they reply.`);
  if (job.outside_window) parts.push(`${job.outside_window} haven't messaged in 24 hours and get it when they next do.`);
  if (job.unconfirmed) parts.push(`${job.unconfirmed} of the failed were being sent when the server restarted and may have arrived.`);
  return { ok: !job.failed, text: parts.join(" ") };
}
