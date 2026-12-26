import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { retainedJob } from '../src/lib/retired-sources.js';

for (const retired of ['employer_old', 'ashby', 'ats-direct']) {
  test(`old ${retired} listings stay retired while cross-listed provider jobs survive`, () => {
    const job = (job_id, sources) => ({job_id, sources, status: 'ACTIVE'});
    assert.equal(retainedJob(job(`${retired}:123`, [retired])), null);
    assert.equal(retainedJob(job(`${retired}:123`, [retired, 'myjobmag'])), null);
    const original = job('myjobmag:123', ['myjobmag', retired]);
    assert.deepEqual(retainedJob(original), {...original, sources: ['myjobmag']});
    assert.deepEqual(original.sources, ['myjobmag', retired]);
    assert.equal(retainedJob(job('camunda:123', ['camunda'])), null);
  });
}

const script = readFileSync(new URL('../src/scripts/filters.js', import.meta.url), 'utf8');
test('OpenedCareer listings require verification within seven days', () => {
  const job = { job_id: 'openedcareer:example', sources: ['openedcareer'] };
  const date = daysAgo => new Date(Date.now() - daysAgo * 86400000).toISOString();
  assert.equal(retainedJob(job), null);
  assert.equal(retainedJob({...job, last_checked_at: date(8)}), null);
  assert(retainedJob({...job, last_checked_at: date(6)}));
});

test('expired Himalayas snapshots are excluded before rendering', () => {
  const job = {job_id:'himalayas:example',sources:['himalayas'],deadline_at:'2020-01-01T00:00:00Z'};
  assert.equal(retainedJob(job), null);
  assert(retainedJob({...job, deadline_at:'2099-01-01T00:00:00Z'}));
  assert(retainedJob({...job, job_id:'other:example', sources:['other']}));
});
const now = Date.parse('2026-09-30T12:00:00Z');
const day = 86400000;
function setup({ allJobs = false } = {}) {
  const source = (id) => `<section data-source-group data-source="${id}" data-limit="10">
    <h3>${id}</h3><div>${['latest', 'day', 'three-days', 'week', 'two-weeks', 'month'].map(p => `<button data-period="${p}" aria-pressed="${p === 'latest'}">${p}</button>`).join('')}</div>
    <p data-source-count></p><div data-source-feed tabindex="0">
    ${Array.from({length: 25}, (_, i) => `<article data-source-card data-job-id="${id === 'all' ? (i < 13 ? 'a' : 'b') : id}-${id === 'all' ? (i < 13 ? i : i - 13) : i}" data-search="Engineer ${i}" data-category="${i % 2 ? 'QA' : 'Software'}" data-published="${i === 24 ? '' : new Date(now - i * day).toISOString()}"></article>`).join('')}
    <p data-source-empty hidden></p><button data-more>Load more jobs</button></div><p data-source-status></p></section>`;
  const dom = new JSDOM(`<form id="job-filters"><input id="job-search"><select id="category-filter"><option value=""></option><option>QA</option></select></form><p id="job-count"></p><p id="no-results" hidden></p>${allJobs ? source('all') : ''}${source('a')}${source('b')}`, {runScripts: 'outside-only'});
  dom.window.Date.now = () => now;
  dom.window.HTMLElement.prototype.scrollTo = function () { this.scrollTop = 0; };
  dom.window.eval(script);
  const doc = dom.window.document;
  const groups = [...doc.querySelectorAll('[data-source-group]')];
  return {dom, doc, groups};
}
const shown = group => [...group.querySelectorAll('[data-source-card]')].filter(c => !c.hidden).length;

test('load more changes only its own source and preserves scroll', () => {
  const {groups:[a,b]} = setup();
  a.querySelector('[data-source-feed]').scrollTop = 100;
  b.querySelector('[data-source-feed]').scrollTop = 50;
  assert.equal(shown(a), 10);
  a.querySelector('[data-more]').click();
  assert.equal(shown(a), 20);
  assert.equal(shown(b), 10);
  assert.equal(a.querySelector('[data-source-feed]').scrollTop, 100);
  assert.equal(b.querySelector('[data-source-feed]').scrollTop, 50);
  a.querySelector('[data-more]').click();
  assert.equal(shown(a), 25);
  assert.equal(a.querySelector('[data-more]').hidden, true);
});

test('bounded periods show all matching jobs while latest keeps its own pagination', () => {
  const {groups:[a,b]} = setup();
  b.querySelector('[data-more]').click();
  for (const [period, expected] of [['day',2],['three-days',4],['week',8],['two-weeks',15],['month',24],['latest',25]]) {
    a.querySelector(`[data-period="${period}"]`).click();
    assert.equal(Number(a.dataset.matching), expected);
    assert.equal(shown(a), period === 'latest' ? Math.min(expected,10) : expected);
    assert.equal(a.querySelector('[data-more]').hidden, period !== 'latest');
    assert.equal(shown(b),20);
    assert.equal(a.querySelectorAll('[aria-pressed="true"]').length,1);
  }
});

test('empty periods retain header and recovery controls; invalid and future dates are excluded', () => {
  const {groups:[a]} = setup();
  for (const [i,card] of [...a.querySelectorAll('[data-source-card]')].entries()) {
    card.dataset.published = i % 2 ? 'invalid' : '2027-01-01T00:00:00Z';
  }
  a.querySelector('[data-period="day"]').click();
  assert.equal(a.hidden,false);
  assert.equal(shown(a),0);
  assert.equal(a.querySelector('[data-source-empty]').hidden,false);
  a.querySelector('[data-period="latest"]').click();
  assert.equal(shown(a),10);
});

test('search/category intersect periods and reset pagination; form stays on page', () => {
  const {dom,doc,groups:[a,b]} = setup();
  a.querySelector('[data-more]').click();
  const search = doc.querySelector('#job-search');
  search.value='ENGINEER 1';
  search.dispatchEvent(new dom.window.Event('input'));
  assert.equal(a.dataset.limit,'10');
  assert.equal(Number(a.dataset.matching),11);
  const category=doc.querySelector('#category-filter');
  category.value='QA';
  category.dispatchEvent(new dom.window.Event('change'));
  assert.equal(Number(a.dataset.matching),6);
  assert.equal(Number(b.dataset.matching),6);
  search.value='no matches';
  search.dispatchEvent(new dom.window.Event('input'));
  assert.equal(doc.querySelector('#no-results').hidden,false);
  assert.equal(a.hidden,false);
  const submit=new dom.window.Event('submit',{cancelable:true});
  doc.querySelector('form').dispatchEvent(submit);
  assert.equal(submit.defaultPrevented,true);
});

test('search and category keep bounded periods fully expanded', () => {
  const {dom,doc,groups:[a]} = setup();
  a.querySelector('[data-period="month"]').click();
  assert.equal(shown(a),24);
  const search = doc.querySelector('#job-search');
  search.value='ENGINEER';
  search.dispatchEvent(new dom.window.Event('input'));
  assert.equal(shown(a),24);
  const category = doc.querySelector('#category-filter');
  category.value='QA';
  category.dispatchEvent(new dom.window.Event('change'));
  assert.equal(shown(a),12);
  assert.equal(a.querySelector('[data-more]').hidden,true);
});


test('All Jobs keeps independent controls and counts shared job identities once', () => {
  const {dom, doc, groups:[all,a,b]} = setup({allJobs:true});
  assert.equal(doc.querySelector('#job-count').textContent, '50 active roles');
  a.querySelector('[data-source-feed]').scrollTop = 80;
  all.querySelector('[data-more]').click();
  assert.equal(shown(all),20);
  assert.equal(shown(a),10);
  assert.equal(a.querySelector('[data-source-feed]').scrollTop,80);
  all.querySelector('[data-period="day"]').click();
  assert.equal(shown(all),2);
  assert.equal(shown(a),10);
  assert.equal(doc.querySelector('#job-count').textContent, '50 active roles');
  const search = doc.querySelector('#job-search');
  search.value='no matches';
  search.dispatchEvent(new dom.window.Event('input'));
  assert.equal(doc.querySelector('#job-count').textContent, '0 active roles');
  assert.equal(doc.querySelector('#no-results').hidden,false);
  assert.equal(shown(b),0);
});

test('a Himalayas listing that expires after the static build is hidden on page load', () => {
  const dom = new JSDOM(`<p id="job-count"></p><section data-source-group data-source="himalayas"><h3>Himalayas</h3><div data-source-feed><article data-source-card data-job-id="expired" data-expires="2020-01-01T00:00:00Z"></article><article data-source-card data-job-id="open" data-expires="2099-01-01T00:00:00Z"></article></div><p data-source-empty hidden></p></section>`, {runScripts:'outside-only'});
  dom.window.eval(script);
  assert.equal(dom.window.document.querySelector('[data-job-id="expired"]').hidden,true);
  assert.equal(dom.window.document.querySelector('[data-job-id="open"]').hidden,false);
  assert.equal(dom.window.document.querySelector('#job-count').textContent,'1 active role');
});
