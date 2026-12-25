// Both source cards point to the same employer vacancy:
// https://www.turn.io/careers/forward-deployed-engineer
const reviewedAliases = new Map([
  ['reviewed_employer_jobs:26f7817d-ca92-4094-a2b5-f22e07a218c4', 'remotejobs_org:cb5c315c-ade4-4edb-a7da-689d2657b436'],
  ['reviewed_employer_jobs:0055f731-cffa-4c74-9c00-8abfa579873d', 'remotejobs_org:e4a6521e-2ff5-453c-87b4-119c7d963b06'],
  ['reviewed_employer_jobs:a9ad80ae-4514-41c0-8062-35963d33748e', 'remotejobs_org:53040c4d-0e3c-49cd-b9f8-508d192eda5d'],
  ['reviewed_employer_jobs:85f4d148-4602-4139-802a-962705133892', 'remotejobs_org:682a668b-d28d-4fc1-bc1d-10d2c910c9b8'],
  ['reviewed_employer_jobs:6f7656fc-9983-48be-bbd3-8b40e0e3027a', 'remotejobs_org:5b444ba6-5a2e-45af-a4b8-8abf01b66dc3'],
  ['reviewed_employer_jobs:950e8ffc-79a5-4626-b1dd-115fcbcddad0', 'remotejobs_org:6b71c171-d984-42d6-b479-f08a360116e3'],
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
