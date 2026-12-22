// Execute the actual annotator with a small DOM stand-in. This checks save
// bookkeeping, not browser layout, hit-testing, navigation or script isolation.
const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
const script = fs.readFileSync(process.argv[2], "utf8");
const scenario = process.argv[3];
const listeners = {};
const windowListeners = {};
const ids = {};
function element(name) {
  return { nodeType: 1, nodeName: name.toUpperCase(), tagName: name.toUpperCase(),
    style: {}, childNodes: [], attributes: {}, classList: { add() {} }, textContent: "",
    isConnected: true,
    appendChild(el) { this.childNodes.push(el); el.parentNode = this; return el; },
    remove() { this.removed = true; this.isConnected = false; }, scrollIntoView() {},
    setAttribute(k,v) { this.attributes[k] = String(v); },
    getAttribute(k) { return this.attributes[k] || ""; },
    getBoundingClientRect() { return this.rect || { left: 20, top: 30, width: 60, height: 20 }; }
  };
}
const body = element("body");
const source = element("button");
const target = element("p");
body.appendChild(source); body.appendChild(target);
const document = {
  body, head: element("head"),
  createElement: element, createElementNS(ns, name) { return element(name); },
  getElementById(id) { return ids[id] ||= element("div"); },
  querySelector() { return null; }, querySelectorAll() { return []; },
  evaluate(xpath) { return { singleNodeValue: xpath.includes("button") || xpath === "/source" ? source : target }; },
  addEventListener(name, fn) { listeners[name] = fn; }
};
let saves = 0;
const window = { scrollX: 0, scrollY: 0, addEventListener(name, fn) { (windowListeners[name] ||= []).push(fn); },
  getExistingAnnotations: async () => scenario === "restore" ? [{ source: "/inner", target: "/target",
    graph_mapping: { source_xpath: "/source", target_xpath: "/target" } }]
    : scenario === "delete" ? [{ source: "/source", target: "/target" }] : [],
  resolveNode: async () => ({ ok: true, node_id: "target", xpath: "/target" }),
  deleteAnnotation: async () => ({ error: "Connection lost", success: false }),
  storeAnnotation: async () => ++saves === 1 ? { error: "Connection lost" } : { success: true }
};
const context = { window, document, Node: { TEXT_NODE: 3, DOCUMENT_NODE: 9 },
  XPathResult: { FIRST_ORDERED_NODE_TYPE: 9 }, setTimeout() {},
  console: { log() {}, warn() {}, error() {} } };
window.document = document;
window.Node = context.Node;
window.XPathResult = context.XPathResult;
vm.runInNewContext(script, context);
function key(key) { return listeners.keydown({ key, preventDefault() {} }); }
(async () => {
  if (scenario === "restore") target.rect = { left: 200, top: 30, width: 80, height: 25 };
  if (window.startSnapshotAnnotator) await window.startSnapshotAnnotator(window);
  await new Promise(setImmediate);
  if (scenario === "restore") {
    const box = body.childNodes.find(el => el.style.border === "3px solid dodgerblue");
    assert.equal(box.style.left, "20px", "Restoring shows the resolved widget, not the inner raw click");
  } else if (scenario === "geometry") {
    window.selectGuidedSource({ xpath: "/source", node_id: "source" });
    const box = body.childNodes.find(el => el.style.border === "3px solid dodgerblue");
    source.rect = { left: 10, top: -170, width: 80, height: 25 };
    for (const update of windowListeners.scroll || []) update();
    assert.equal(box.style.top, "-170px", "Highlight follows a scrolled source");
    assert.equal(box.style.width, "80px", "Highlight uses the current source bounds");
  } else if (scenario === "delete") {
    assert.equal(window._annotatedPairs.length, 1);
    await key("Backspace");
    assert.equal(window._annotatedPairs.length, 1, "A refused deletion must leave the saved arrow visible");
  } else {
    window.selectGuidedSource({ xpath: "/source", node_id: "source" });
    await listeners.click({ shiftKey: true, target, clientX: 0, clientY: 0, preventDefault() {}, stopPropagation() {} });
    await key("Enter");
    assert.equal(window._annotatedPairs.length, 0);
    await key("Enter");
    assert.equal(saves, 2, "Retry must retain the failed selection");
    assert.equal(window._annotatedPairs.length, 1);
  }
})().catch(error => { process.stderr.write(String(error.stack)); process.exitCode = 1; });
