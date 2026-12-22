const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const scenario = process.argv[3];
const elements = {}, events = {}, calls = [];
function element() {
  return { style: {}, dataset: {}, hidden: false, disabled: false,
    addEventListener(name, cb) { this[name] = cb; }, setAttribute(name, value) { this[name] = value; },
    getBoundingClientRect() { return {left: 10, top: 20, width: 1366, height: 900}; } };
}
const buttons = ['yes', 'no', 'unsure'].map(answer => ({...element(), dataset: {answer}}));
const frame = elements['snapshot-frame'] = element();
frame.contentWindow = element();
frame.contentDocument = {evaluate: () => ({singleNodeValue: {nodeType: 1,
  getBoundingClientRect: () => ({left: 30, top: 40, width: 80, height: 20})}})};
elements.workspace = {dataset: {snapshot: 'page1'}};
vm.runInNewContext(fs.readFileSync(process.argv[2], 'utf8'), {
  window: {addEventListener() {}}, localStorage: {getItem: () => 'AAAA-AAAA'},
  XPathResult: {FIRST_ORDERED_NODE_TYPE: 9},
  document: {getElementById: id => elements[id] ||= element(), querySelectorAll: () => buttons},
  fetch: async (url, opts = {}) => {
    calls.push({url, opts});
    if (opts.method === 'POST') {
      if (scenario === 'lost') throw new Error('Failed to fetch');
      return {ok: true, json: async () => ({success: true})};
    }
    return {ok: true, json: async () => ({graph_sha256: 'graph', snapshot_sha256: 'snapshot',
      pairs: [0, 1].map(i => ({source_xpath: '/button', target_xpath: '/p', answer: null}))})};
  }
});
(async () => {
  await frame.load();
  assert.equal(elements['mark-a'].hidden, false);
  assert.equal(elements['mark-b'].style.width, '80px');
  assert.equal(buttons[0].disabled, false);
  await buttons[0].onclick();
  assert.equal(calls.length, 2);
  const body = JSON.parse(calls[1].opts.body);
  assert.equal(body.pair_index, 0);
  assert.equal(body.answer, 'yes');
  assert.equal(body.graph_sha256, 'graph');
  assert.equal(calls[1].url, '/api/optional-review/page1');
  assert.equal(elements['review-position'].textContent, 'Pair 1 of 2');  // An answer never moves on.
  assert.equal(elements['review-message'].textContent, scenario === 'lost' ?
    'Save not confirmed: Failed to fetch. Reload to check.' : 'Review saved.');
  if (scenario !== 'lost') {
    assert.equal(buttons[0]['aria-pressed'], 'true');
    elements['review-next'].onclick();
    assert.equal(elements['review-position'].textContent, 'Pair 2 of 2');
  }
})().catch(error => { process.stderr.write(error.stack); process.exitCode = 1; });
