// Scaling changes display size, never the captured page's layout viewport.
window.fitSnapshot = function (stage, size, frame, zoom = 1) {
  const scale = Math.min(stage.clientWidth / 1366, stage.clientHeight / 900) * zoom;
  frame.style.width = "1366px";
  frame.style.height = "900px";
  frame.style.transform = `scale(${scale})`;
  size.style.width = `${1366 * scale}px`;
  size.style.height = `${900 * scale}px`;
  return scale;
};
(function () {
  const stage = document.getElementById("snapshot-stage");
  const size = document.getElementById("snapshot-size");
  const frame = document.getElementById("snapshot-frame");
  const zoom = document.getElementById("snapshot-zoom");
  const update = () => window.fitSnapshot(stage, size, frame, Number(zoom.value));
  zoom.addEventListener("change", update);
  window.addEventListener("resize", update);
  if (window.ResizeObserver) new ResizeObserver(update).observe(stage);
  update();
})();
