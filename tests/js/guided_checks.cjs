const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
const elements = {}, events = {}, requests = [], pending = [];
function element() { return { style: {}, dataset: {}, setAttribute() {}, appendChild() {}, replaceChildren() {} }; }
const frame = element();
frame.contentWindow = { selectGuidedSource() {} };
frame.addEventListener = (name, fn) => { events[name] = fn; };
elements["snapshot-frame"] = frame;
elements["walk-panel"] = { dataset: { snapshot: "page1" } };
const sources = [{ node_id: "source", role: "button", name: "", state: "unfinished", target_count: 0 },
  { node_id: "later", role: "link", name: "Later", state: "unfinished", target_count: 0 }];
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), {
  window: { attachAnnotationAPI() {}, startSnapshotAnnotator: async () => {} },
  document: { getElementById: id => elements[id] ||= element(), createElement: element },
  localStorage: { getItem: () => "AAAA-AAAA" },
  fetch: async (url, options = {}) => {
    if (options.method === "POST") {
      requests.push(JSON.parse(options.body));
      return new Promise(resolve => pending.push(() => resolve({ ok: true, json: async () => ({ success: true }) })));
    }
    return { ok: true, json: async () => ({ sources, current_source: "source", total: 2, reviewed: 0 }) };
  }
});
(async () => {
  await events.load();
  const first = elements["walk-next"].onclick();
  const second = elements["walk-next"].onclick();
  assert.equal(requests.length, 1, "Only one position save may be in flight");
  assert.equal(frame.contentWindow.walkBusy, true);
  pending.shift()();
  await first; await second;
  assert.equal(frame.contentWindow.walkBusy, false);
  assert.equal(elements["walk-position"].textContent, "Source 2 of 2");
})().catch(error => { process.stderr.write(String(error.stack)); process.exitCode = 1; });
