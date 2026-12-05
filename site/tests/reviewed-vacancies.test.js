import assert from 'node:assert/strict';
import test from 'node:test';
import { uniqueVacancies, vacancyId } from '../src/lib/reviewed-vacancies.js';

const hiringCafe = {
  job_id: 'hiringcafe:ojtl1h11cvuqat60',
  sources: ['hiringcafe'],
};
const himalayas = {
  job_id: 'himalayas:https://himalayas.app/companies/turn/jobs/forward-deployed-engineer',
  sources: ['himalayas'],
};

test('reviewed source aliases publish one vacancy and keep a singleton if the other closes', () => {
  assert.equal(vacancyId(hiringCafe.job_id), himalayas.job_id);
  for (const listings of [[hiringCafe, himalayas], [himalayas, hiringCafe]]) {
    assert.deepEqual(uniqueVacancies(listings), [
      {...himalayas, sources: ['himalayas', 'hiringcafe']},
    ]);
  }
  assert.deepEqual(uniqueVacancies([hiringCafe]), [hiringCafe]);
  assert.deepEqual(uniqueVacancies([himalayas]), [himalayas]);
});
