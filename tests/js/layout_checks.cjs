const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
const elements = {
  "snapshot-stage": { clientWidth: 800, clientHeight: 600 },
  "snapshot-size": { style: {} }, "snapshot-frame": { style: {} },
  "snapshot-zoom": { value: "1", addEventListener() {} }
};
const window = { addEventListener() {} };
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), {
  window, document: { getElementById: id => elements[id] }
});
const frame = elements["snapshot-frame"], size = elements["snapshot-size"], stage = elements["snapshot-stage"];
assert.equal(frame.style.width, "1366px");
assert.equal(frame.style.height, "900px");
assert.equal(Number.parseFloat(size.style.width), 800);
stage.clientWidth = 500;
window.fitSnapshot(stage, size, frame, 2);
assert.equal(frame.style.width, "1366px", "Zoom must not reflow the page");
assert.equal(frame.style.height, "900px");
assert.equal(Number.parseFloat(size.style.width), 1000);
