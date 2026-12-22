// The side panel says whether a save was confirmed, and keeps the checklist
// closed when the walk cannot load (for example on a full page).
const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
const scenario = process.argv[3];
const elements = {}, events = {};
function element() {
  return { style: {}, dataset: {}, textContent: "", disabled: false,
    setAttribute() {}, appendChild() {}, replaceChildren() {} };
}
const frame = element();
frame.contentWindow = { selectGuidedSource() {} };
frame.addEventListener = (name, fn) => { events[name] = fn; };
elements["snapshot-frame"] = frame;
elements["walk-panel"] = { dataset: { snapshot: "page1" } };
const sources = [{ node_id: "source", role: "button", name: "Go", state: "unfinished", target_count: 0 }];
const FULL = "This page already has three annotators. Please choose another page.";
const REFUSED = "Review targets after saving them; remove targets before choosing none or unsure.";
let gets = 0;
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), {
  window: { attachAnnotationAPI() {}, startSnapshotAnnotator: async () => {} },
  document: { getElementById: id => elements[id] ||= element(), createElement: element },
  localStorage: { getItem: () => "AAAA-AAAA" },
  fetch: async (url, options = {}) => {
    if (options.method === "POST") {
      if (scenario === "lost") throw new TypeError("Failed to fetch");
      if (scenario === "refused") return { ok: false, json: async () => ({ error: REFUSED }) };
      return { ok: true, json: async () => ({ success: true }) };
    }
    gets++;
    if (scenario === "full") return { ok: false, json: async () => ({ error: FULL }) };
    if (scenario === "refresh" && gets > 1) throw new TypeError("Failed to fetch");
    return { ok: true, json: async () => ({ sources, current_source: "source", total: 1, reviewed: 0 }) };
  }
});
(async () => {
  await events.load();
  if (scenario === "full") {
    assert.equal(elements["walk-position"].textContent, FULL);
    assert.equal(elements["walk-complete"].disabled, true, "No completing a page that did not load");
    return;
  }
  await elements["walk-decisions"].onclick({ target: { dataset: { state: "none" } } });
  assert.equal(elements["walk-message"].textContent, {
    refresh: "Saved, but the checklist didn't refresh. Reload to check.",
    lost: "Save not confirmed: Failed to fetch. Reload to check.",
    refused: `Save not confirmed: ${REFUSED.slice(0, -1)}. Reload to check.`,
  }[scenario]);
})().catch(error => { process.stderr.write(String(error.stack)); process.exitCode = 1; });
