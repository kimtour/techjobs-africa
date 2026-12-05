import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { listingExpiresAt } from '../src/lib/job-expiry.js';

const document = new JSDOM(readFileSync(new URL('../dist/index.html', import.meta.url), 'utf8')).window.document;
const hiringCafe = new URL(document.querySelector('#hiringcafe-search').href);
assert.equal(hiringCafe.origin + hiringCafe.pathname, 'https://hiringcafe.com/classic');
const search = JSON.parse(hiringCafe.searchParams.get('searchState'));
assert.equal(search.dateFetchedPastNDays, 21);
assert.deepEqual(search.locations.map(location => location.formatted_address), ['Nairobi County, Kenya', 'Kenya']);
assert.deepEqual(search.locations[0].workplace_types, []);
assert.deepEqual(search.locations[0].options.flexible_regions, [
  'anywhere_in_country', 'anywhere_in_continent', 'anywhere_in_world',
]);
assert.deepEqual(search.locations[1].workplace_types, ['Remote']);
const payload = JSON.parse(readFileSync(new URL('../src/data/jobs.json', import.meta.url), 'utf8'));
const retired = source => ['bebee', 'ashby'].includes(source) || source.startsWith('employer_');
const expected = payload.jobs.filter(job => job.status === 'ACTIVE'
  && job.eligibility_level !== 'RESTRICTED'
  && !(Date.parse(listingExpiresAt(job)) <= Date.now())
  && !retired(job.job_id.split(':')[0])
  && job.sources.some(source => !retired(source)));
const allCards = [...document.querySelectorAll('[data-source="all"] [data-job-id]')];
assert.deepEqual(allCards.map(card => card.dataset.jobId).sort(), expected.map(job => job.job_id).sort());
assert.equal(document.querySelector('[data-source="company_careers"], [data-source="ashby"]'), null);
assert.equal(document.querySelector('#direct-filter, #employer-filter, #sector-filter'), null);
assert.equal(document.querySelector('[data-employer], [data-direct], [data-sectors]'), null);
const panels = [...document.querySelectorAll('[data-source-group]')]
  .sort((a, b) => Number(a.style.order) - Number(b.style.order));
if (expected.length) assert.equal(panels[0].dataset.source, 'all');
const himalayas = document.querySelector('[data-source="himalayas"]');
assert(himalayas, 'Himalayas keeps its header and controls even when empty');
assert.equal(himalayas.querySelector('.source-provider a')?.href, 'https://himalayas.app/');
const expectedHimalayas = expected.filter(job => job.sources.includes('himalayas'));
const copies = new Map();
for (const card of document.querySelectorAll('[data-job-id]')) {
  const id = card.dataset.jobId;
  if (!copies.has(id)) copies.set(id, []);
  copies.get(id).push(card);
}
assert.deepEqual([...himalayas.querySelectorAll('[data-job-id]')].map(card => card.dataset.jobId).sort(),
  expectedHimalayas.map(job => job.job_id).sort());
for (const job of expectedHimalayas) {
  for (const card of copies.get(job.job_id) ?? []) {
    assert.equal(card.querySelector('.job-title')?.getAttribute('href'), job.preferred_apply_url);
    assert(card.querySelector('.source')?.textContent.includes('Himalayas'));
    if (job.source_updated_at && !job.published_at && !job.published_date) {
      assert(card.querySelector('.posted')?.textContent.includes('Updated:'));
    }
  }
}
for (const [source, name, home] of [['jobicy', 'Jobicy', 'https://jobicy.com/'], ['remoteok', 'Remote OK', 'https://remoteok.com/']]) {
  const panel = document.querySelector(`[data-source="${source}"]`);
  assert(panel, `${name} retains its panel when empty`);
  assert.equal(panel.querySelector('.source-provider a')?.href, home);
  assert.deepEqual([...panel.querySelectorAll('[data-job-id]')].map(c => c.dataset.jobId).sort(),
    expected.filter(j => j.sources.includes(source)).map(j => j.job_id).sort());
  for (const job of expected.filter(j => j.sources.includes(source))) {
    for (const card of copies.get(job.job_id) ?? []) {
      const link = card.querySelector('.job-title');
      assert.equal(link?.getAttribute('href'), job.preferred_apply_url);
      assert(!link?.relList.contains('nofollow'));
      assert(card.querySelector('.source')?.textContent.includes(name));
    }
  }
}
const verified = expected.filter(job => job.sources.includes('verified_ats'));
const verifiedPanel = document.querySelector('[data-source="verified_ats"]');
assert.deepEqual([...(verifiedPanel?.querySelectorAll('[data-job-id]') ?? [])]
  .map(card => card.dataset.jobId).sort(), verified.map(job => job.job_id).sort());
for (const job of verified) {
  const card = [...verifiedPanel.querySelectorAll('[data-job-id]')].find(card => card.dataset.jobId === job.job_id);
  assert.match(job.preferred_apply_url, /^https:\/\/(?:job-boards(?:\.eu)?\.greenhouse\.io|jobs\.ashbyhq\.com)\//);
  assert.equal(card.querySelector('.job-title').href, job.preferred_apply_url);
  assert.equal(card.dataset.expires, listingExpiresAt(job));
}
for (const panel of panels) {
  assert(!retired(panel.dataset.source));
  assert(panel.querySelector('h3'));
  assert(panel.querySelector('[data-period="latest"]'));
  assert.equal(panel.querySelector('[data-source-feed] h3'), null);
  assert.equal(panel.querySelector('[data-source-feed] [data-period]'), null);
}
console.log(`Verified ${panels.length} source panels and ${allCards.length} accepted jobs; retired feeds and filters are absent.`);
