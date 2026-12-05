const VERIFIED_WINDOW_MS = 21 * 24 * 60 * 60 * 1000;

/** @param {import('./jobs').Job} job */
export function listingExpiresAt(job) {
  if (job.job_id.startsWith('himalayas:')) return job.deadline_at;
  if (!job.job_id.startsWith('verified_ats:') || !job.published_at) return undefined;

  const windowEnd = Date.parse(job.published_at) + VERIFIED_WINDOW_MS;
  if (!Number.isFinite(windowEnd)) return undefined;
  const deadline = Date.parse(job.deadline_at ?? '');
  return new Date(Number.isFinite(deadline) ? Math.min(deadline, windowEnd) : windowEnd)
    .toISOString();
}
