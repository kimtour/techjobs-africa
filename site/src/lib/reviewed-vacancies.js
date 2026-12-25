// Both source cards point to the same employer vacancy:
// https://www.turn.io/careers/forward-deployed-engineer
const reviewedAliases = new Map([
  [
    'hiringcafe:ojtl1h11cvuqat60',
    'himalayas:https://himalayas.app/companies/turn/jobs/forward-deployed-engineer',
  ],
]);

/** @param {string} jobId */
export const vacancyId = jobId => reviewedAliases.get(jobId) ?? jobId;

/** @template {{job_id: string, sources: string[]}} T
 * @param {T[]} listings
 * @returns {T[]}
 */
export function uniqueVacancies(listings) {
  /** @type {Map<string, T>} */
  const byVacancy = new Map();
  for (const listing of listings) {
    const id = vacancyId(listing.job_id);
    const existing = byVacancy.get(id);
    if (!existing) {
      byVacancy.set(id, listing);
      continue;
    }
    // Keep the original application link of the preferred source.
    const preferred = listing.job_id === id ? listing : existing;
    byVacancy.set(id, {
      ...preferred,
      sources: [...new Set([...preferred.sources, ...existing.sources, ...listing.sources])],
    });
  }
  return [...byVacancy.values()];
}
