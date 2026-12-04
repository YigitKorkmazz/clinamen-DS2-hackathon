const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync('app/static/app.js', 'utf8');
const start = app.indexOf('  function renderEvidence(turn) {');
const end = app.indexOf('  // ---- actions', start);
const esc = value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
const context = {window: {}, esc, icon: {layers: ''}, CHOICE: {},
  i18n: (key, args = {}) => key === 'detailsSummary' ? `${args.n} sources` : key};
vm.createContext(context);
vm.runInContext(app.slice(start, end), context);
const source = {dataset: 'bike_stations', title: 'Bike stations <safe>', catalog_id: 'bikes', endpoint: 'https://example.test',
  fetched_at: '2026-12-04T14:03:00Z', params: {}, records: 2, total_available: null};
const evidence = {sources: [source, {...source, params: {page: 2}}], sensors: [], periods: [], charts: [], tool_calls: []};
const html = context.renderEvidence({evidence, settled: {}});
assert.match(html, /class="answer-sources"/);
assert.match(html, /1 sources/);
assert.equal((html.match(/Bike stations &lt;safe&gt;/g) || []).length, 1, 'one visible label per dataset');
assert.doesNotMatch(html, /<safe>|air_sensors|city_districts/);
assert.doesNotMatch(html, /fetched|2026-12-04|14:03/, 'the fetch time is not shown');
assert.doesNotMatch(context.renderEvidence({evidence: {...evidence, sources: []}}), /class="answer-sources"/);
const reference = {url: 'https://environment.ec.europa.eu/topics/air/air-quality/eu-air-quality-standards_en',
  title: 'Official <reference>', status: 'stale', checked_at: '2026-12-04T14:03:00Z'};
const refs = context.renderEvidence({evidence: {...evidence, sources: [], references: [reference]}, settled: {}});
assert.match(refs, /Official &lt;reference&gt;/);
assert.match(refs, /referenceStale/);
assert.match(refs, /2026-12-04/);
assert.match(refs, /rel="noopener noreferrer"/);
const bad = context.renderEvidence({evidence: {...evidence, sources: [], references: [{...reference, url: 'javascript:alert(1)'}]}, settled: {}});
assert.doesNotMatch(bad, /javascript:|Official &lt;reference&gt;/);
console.log('source summaries contain only returned datasets, deduplicate requests and escape labels');
