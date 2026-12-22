// Practice 5 in the browser (Sol's audit of the launch fixes, 20 Dec 2026): the page's own load says it is an opening
// (opened=1) and later refreshes don't; what the check forgets is dropped; Back to List pressed while the checklist
// is still refreshing after a save still records the leave. Usage: node practice_leave.cjs <repo>
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const repo = process.argv[2];
const code = "AAAA-1111";
const key = `practice-events:${code}:practice_5`;
const data = new Map([["study_code", code], [key, JSON.stringify(["left_page"])]]);
const localStorage = {
  getItem: (k) => data.has(k) ? data.get(k) : null,
  setItem: (k, v) => data.set(k, String(v)),
  removeItem: (k) => data.delete(k),
};
const elements = new Map();
let frameLoad;
const frame = { contentWindow: { selectGuidedSource() {} }, addEventListener: (e, h) => { if (e === "load") frameLoad = h; } };
const element = () => ({ addEventListener() {}, appendChild() {}, replaceChildren() {}, setAttribute() {},
  querySelectorAll: () => [], style: {}, dataset: { snapshot: "practice_5" } });
elements.set("snapshot-frame", frame);
const document = { getElementById: (id) => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); },
  createElement: element, querySelector: element };

const sources = [{ node_id: "hours", name: "See today's hours", state: "unfinished", target_count: 0 },
                 { node_id: "rules", name: "Pool rules", state: "unfinished", target_count: 1 }];
const requests = [];
let hold = null;
const fetch = async (url) => {
  const query = new URL(url, "http://x").searchParams;
  requests.push({ opened: query.get("opened"), events: query.get("events") });
  const opening = query.get("opened") === "1";
  const body = { practice: true, sources, current_source: "rules", total: 2, reviewed: 0,
    practice_check: { items: [], notes: [], on_leave: "left_page",
      record: opening ? ["came_back"] : [], forget: opening ? ["left_page"] : [] } };
  if (hold) return new Promise(resolve => { hold = () => resolve({ ok: true, json: async () => body }); });
  return { ok: true, json: async () => body };
};
vm.runInNewContext(fs.readFileSync(path.join(repo, "app/guided_walk.js"), "utf8"), {
  document, localStorage, fetch, window: { attachAnnotationAPI() {}, async startSnapshotAnnotator() {} } });

(async () => {
  await frameLoad();
  assert.deepEqual(requests[0], { opened: "1", events: "left_page" }, "the page's own load is an opening");
  assert.deepEqual(JSON.parse(data.get(key)), ["came_back"], "the judged leave is dropped, the return kept");
  // A save's refresh is not an opening; Back to List pressed before it returns still records the leave.
  hold = true;
  const refreshing = frame.contentWindow.onAnnotationsChanged();
  await new Promise(resolve => setImmediate(resolve));
  document.getElementById("back-to-list").onclick();
  assert.deepEqual(JSON.parse(data.get(key)), ["came_back", "left_page"], "Back to List during the refresh");
  hold();
  await refreshing;
  assert.equal(requests[1].opened, null, "a refresh is not an opening");
  console.log("practice leave ok");
})().catch(error => { process.stderr.write(String(error.stack)); process.exitCode = 1; });
