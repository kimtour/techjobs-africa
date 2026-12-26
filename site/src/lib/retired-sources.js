/** Filter old accepted exports until ingestion migrates the private snapshot.
 * @param {string} source
 */
export const isRetiredSource = source => ['bebee', 'ashby', 'ats-direct', 'verified_ats', 'jobicy', 'remoteok', 'linkedin', 'jsearch', 'expertini', 'careerjet', 'camunda', 'blacksmith', 'sdg', 'we_work_remotely', 'remotejobs_org'].includes(source) || source.startsWith('employer_');

/** @param {import('./jobs').Job} job */
export function listingExpiresAt(job) {
  const openedCareer = job.job_id.startsWith('openedcareer:');
  if (openedCareer || job.job_id.startsWith('remowork:') || job.job_id.startsWith('reviewed_employer_jobs:')) {
    const lastChecked = Date.parse(job.last_checked_at ?? '');
    return new Date(Number.isFinite(lastChecked) ? lastChecked + (openedCareer ? 7 : 1) * 24 * 60 * 60 * 1000 : 0).toISOString();
  }
  if (job.job_id.startsWith('himalayas:') || job.job_id.startsWith('kenya_moja:')) return job.deadline_at;
}

/** @param {import('./jobs').Job} job */
export function retainedJob(job) {
  const expiry = listingExpiresAt(job);
  if (expiry && Date.parse(expiry) <= Date.now()) return null;
  if (isRetiredSource(job.job_id.split(':', 1)[0])) return null;
  if (job.job_id.startsWith('hiringcafe:') && !job.category) return null;
  const sources = job.sources.filter(source => !isRetiredSource(source));
  if (!sources.length) return null;
  return { ...job, sources };
}
