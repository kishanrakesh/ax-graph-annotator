// No study code is left in the browser after Switch code or withdrawal (Sol's audit of the launch fixes, 20 Dec 2026).
// Practice checkpoints are kept under "practice-events:<code>:<page>" (app/guided_walk.js), so the code was still in a
// key name after both, and the code alone can resume study work. Usage: node code_storage.cjs <repo>
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const repo = process.argv[2];
const data = new Map();
const localStorage = {
  get length() { return data.size; },
  key(index) { return [...data.keys()][index] ?? null; },
  getItem(key) { return data.has(key) ? data.get(key) : null; },
  setItem(key, value) { data.set(key, String(value)); },
  removeItem(key) { data.delete(key); },
};
// Anything in this browser that holds the code, in a key or a value, with or without its dash.
const holding = (code) => [...data].filter(([key, value]) =>
  [code, code.replace(/-/g, "")].some(form => key.includes(form) || value.includes(form)));

function setup(fetch, snapshot = "practice_3") {
  const elements = new Map();
  let frameLoad;
  const frame = {
    contentWindow: { selectGuidedSource() {} },
    addEventListener(event, handler) { if (event === "load") frameLoad = handler; },
  };
  const element = () => ({
    addEventListener() {}, appendChild() {}, replaceChildren() {}, setAttribute() {},
    querySelectorAll: () => [], style: {}, dataset: { snapshot },
  });
  elements.set("snapshot-frame", frame);
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    createElement: element,
    querySelector: element,
  };
  const context = vm.createContext({
    document, localStorage, fetch, confirm: () => true, alert() {}, console,
    location: { reload() {} },
    window: { attachAnnotationAPI() {}, async startSnapshotAnnotator() {} },
  });
  return { context, document, loadFrame: () => frameLoad() };
}

const inline = (file) => fs.readFileSync(path.join(repo, "templates", file), "utf8").match(/<script>([\s\S]*?)<\/script>/)[1];

// One practice page visited with `code`: its checkpoint is saved, and the events it sends back are returned.
async function practiceVisit(code, record = ["tea_saved"]) {
  data.set("study_code", code);
  const sent = [];
  const walk = {
    practice: true, practice_check: { record, items: [], notes: [] },
    sources: [{ node_id: "source", name: "Book a slot", state: "unfinished", target_count: 1 }],
    current_source: "source", total: 1, reviewed: 0,
  };
  const tab = setup(async (url) => { sent.push(new URL(url, "http://x").searchParams.get("events")); return { ok: true, json: async () => walk }; });
  vm.runInContext(fs.readFileSync(path.join(repo, "app/guided_walk.js"), "utf8"), tab.context);
  await tab.loadFrame();
  return sent;
}

function indexPage() {
  const page = setup(async () => ({ ok: true, json: async () => [] }));
  vm.runInContext(inline("index.html"), page.context);
  return page;
}

async function withdraw(typed) {
  const page = setup(async () => ({ ok: true, json: async () => ({ success: true }) }));
  vm.runInContext(inline("withdraw.html"), page.context);
  page.document.getElementById("code").value = typed;
  await page.document.getElementById("delete").onclick();
  assert.equal(page.document.getElementById("result").textContent, "Your records have been deleted.");
}

async function main() {
  const A = "AAAA-1111", B = "BBBB-2222";

  // Practice checkpoints still work for the code in use: saved, then sent back on the next visit.
  assert.deepEqual(await practiceVisit(A), [null]);
  assert.ok(holding(A).some(([key]) => key.startsWith("practice-events:")), "the checkpoint is kept for the code");
  assert.deepEqual(await practiceVisit(A, []), ["tea_saved"]);

  // Switch code leaves nothing that holds the old code.
  vm.runInContext("logout()", indexPage().context);
  assert.deepEqual(holding(A), [], "Switch code left the old code in this browser");

  // ... and the next code starts its practice fresh.
  assert.deepEqual(await practiceVisit(B, []), [null]);

  // Withdrawal leaves nothing that holds the withdrawn code, however it was typed.
  await practiceVisit(B);
  await withdraw("bbbb2222");
  assert.deepEqual(holding(B), [], "withdrawal left the withdrawn code in this browser");

  // Withdrawing another code from this browser leaves the code in use and its checkpoints alone.
  await practiceVisit(A);
  await withdraw(B);
  assert.equal(data.get("study_code"), A);
  assert.ok(holding(A).some(([key]) => key.startsWith("practice-events:")));

  // A new code stored over an old one (the consent screen's "I've written it down") drops the old code's
  // checkpoints when the page list opens.
  data.set("study_code", B);
  indexPage();
  assert.deepEqual(holding(A), [], "the page list kept an earlier code's checkpoints");
  console.log("code storage ok");
}

main().catch(error => { process.stderr.write(String(error.stack)); process.exitCode = 1; });
