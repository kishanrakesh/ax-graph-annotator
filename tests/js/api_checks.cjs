const fs = require("fs");
const vm = require("vm");
const assert = require("assert/strict");
const window = {}, child = {}, requests = [];
let accepted = true;
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), { window,
  fetch: async (url, options) => {
    requests.push({ url, ...options });
    return { ok: accepted, json: async () => accepted ? { success: true } : { error: "Refused" } };
  }
});
(async () => {
  window.attachAnnotationAPI(child, "page1", "AAAA-AAAA");
  await child.storeAnnotation("/source", "/target", null, "Label");
  const request = requests.pop();
  assert.equal(request.url, "/api/annotations/page1");
  assert.deepEqual(JSON.parse(request.body), { source: "/source", target: "/target",
    source_text: null, target_text: "Label", annotator: "AAAA-AAAA" });
  accepted = false;
  await assert.rejects(child.getExistingAnnotations(), /Refused/);
  await assert.rejects(child.deleteAnnotation("/source", "/target"), /Refused/);
})().catch(error => { process.stderr.write(String(error.stack)); process.exitCode = 1; });
