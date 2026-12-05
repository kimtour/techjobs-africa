/** Filter old accepted exports until ingestion migrates the private snapshot.
 * @param {string} source
 */
const isRetiredSource = source => ['bebee', 'ashby', 'verified_ats'].includes(source) || source.startsWith('employer_');

/** @param {import('./jobs').Job} job */
export function listingExpiresAt(job) {
  if (job.job_id.startsWith('himalayas:')) return job.deadline_at;
  if (job.job_id.startsWith('hiringcafe:') && job.published_at) {
    const date = Date.parse(job.published_at);
    if (Number.isFinite(date)) return new Date(date + 21 * 86400000).toISOString();
  }
}

/** @param {import('./jobs').Job} job */
export function retainedJob(job) {
  const expiry = listingExpiresAt(job);
  if (expiry && Date.parse(expiry) <= Date.now()) return null;
  if (isRetiredSource(job.job_id.split(':', 1)[0])) return null;
  const sources = job.sources.filter(source => !isRetiredSource(source));
  if (!sources.length) return null;
  return { ...job, sources };
}
