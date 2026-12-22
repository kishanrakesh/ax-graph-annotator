// This script runs in the trusted parent, never in the captured document.
window.attachAnnotationAPI = function (snapshotWindow, snapshotId, code) {
  const path = encodeURIComponent(snapshotId);
  async function requestJSON(url, method = "GET", body) {
    const response = await fetch(url, { method,
      headers: { "Content-Type": "application/json" },
      ...(body ? { body: JSON.stringify(body) } : {}) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || result.message || "The server refused this request.");
    return result;
  }
  snapshotWindow.getExistingAnnotations = () => requestJSON(`/api/annotations/${path}?code=${encodeURIComponent(code)}`);
  snapshotWindow.resolveNode = (xpath, kind, text) =>
    requestJSON(`/api/resolve/${path}`, "POST", { xpath, kind, text });
  snapshotWindow.storeAnnotation = (source, target, source_text, target_text) =>
    requestJSON(`/api/annotations/${path}`, "POST", { source, target, source_text, target_text, annotator: code });
  snapshotWindow.deleteAnnotation = (source, target) =>
    requestJSON(`/api/annotations/${path}`, "DELETE", { source, target, annotator: code });
};
