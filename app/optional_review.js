// Read-only snapshot: no first-pass annotator or selection API is loaded here.
(function () {
  const frame = document.getElementById('snapshot-frame');
  const page = document.getElementById('workspace').dataset.snapshot;
  const message = document.getElementById('review-message');
  const buttons = [...document.querySelectorAll('[data-answer]')];
  let code = '', pairs = [], hashes = {}, current = 0, busy = false, ready = false, failure = '';
  try { code = localStorage.getItem('study_code') || ''; } catch (error) {}
  if (!code) { window.location.href = '/'; return; }

  function bounds(xpath) {
    const doc = frame.contentDocument;
    const path = xpath.replace(/\/#text\[(\d+)\]/g, '/text()[$1]');
    const node = doc.evaluate(path, doc, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
    if (!node) throw new Error('The saved page and its graph disagree here. Please report this page.');
    if (node.nodeType === 3) {
      const range = doc.createRange();
      range.selectNodeContents(node);
      return range.getBoundingClientRect();
    }
    return node.getBoundingClientRect();
  }

  function mark() {
    if (!ready || !pairs.length) return;
    const pair = pairs[current];
    try {
      const rects = [bounds(pair.source_xpath), bounds(pair.target_xpath)];
      if (rects.some(r => !r.width || !r.height)) throw new Error('The marked parts cannot be displayed. Please report this page.');
      const scale = frame.getBoundingClientRect().width / 1366;
      ['a', 'b'].forEach((name, i) => {
        const box = document.getElementById(`mark-${name}`), r = rects[i];
        box.hidden = false;
        box.style.left = `${r.left * scale}px`;
        box.style.top = `${r.top * scale}px`;
        box.style.width = `${r.width * scale}px`;
        box.style.height = `${r.height * scale}px`;
      });
      return true;
    } catch (error) {
      ['a', 'b'].forEach(name => { document.getElementById(`mark-${name}`).hidden = true; });
      message.textContent = error.message;
      buttons.forEach(button => { button.disabled = true; });
      return false;
    }
  }

  // New start of a view [start, start + size) that shows both spans [a0, a1] and [b0, b1]
  // with a margin; if they can't both fit, A near the start with B after it.
  function place(start, size, a, b, margin) {
    const lo = Math.min(a[0], b[0]), hi = Math.max(a[1], b[1]);
    if (hi - lo + 2 * margin > size) return a[0] - margin;
    if (lo - margin >= start && hi + margin <= start + size) return start;  // Already in view.
    return lo - (size - (hi - lo)) / 2;
  }

  // When a pair opens, scroll the saved page (and, zoomed in, the stage) to its marks.
  function reveal() {
    if (!ready || !pairs.length) return;
    const pair = pairs[current];
    let rects;
    try { rects = [bounds(pair.source_xpath), bounds(pair.target_xpath)]; } catch (error) { return; }
    const win = frame.contentWindow;
    const x = place(0, win.innerWidth, [rects[0].left, rects[0].right], [rects[1].left, rects[1].right], 60);
    const y = place(0, win.innerHeight, [rects[0].top, rects[0].bottom], [rects[1].top, rects[1].bottom], 60);
    if (x || y) win.scrollTo(win.scrollX + x, win.scrollY + y);
    if (!mark()) return;
    const stage = document.getElementById('snapshot-stage');
    const view = stage.getBoundingClientRect();
    const [a, b] = ['a', 'b'].map(name => document.getElementById(`mark-${name}`).getBoundingClientRect());
    stage.scrollLeft += place(view.left, stage.clientWidth, [a.left, a.right], [b.left, b.right], 40) - view.left;
    stage.scrollTop += place(view.top, stage.clientHeight, [a.top, a.bottom], [b.top, b.bottom], 40) - view.top;
  }

  function show() {
    document.getElementById('review-position').textContent = pairs.length ? `Pair ${current + 1} of ${pairs.length}` : '';
    // A refusal or load error stays: a resize or zoom (which call show) must not replace it, and nothing
    // claims "No pairs" before the pairs have loaded.
    message.textContent = failure || (!ready ? '' : pairs.length ? (pairs[current].answer ? 'Review saved.' : '')
      : 'No pairs are available.');
    document.getElementById('review-previous').disabled = busy || current === 0;
    document.getElementById('review-next').disabled = busy || current >= pairs.length - 1;
    buttons.forEach(button => {
      button.disabled = busy || !ready || !pairs.length;
      button.setAttribute('aria-pressed', String(pairs[current]?.answer === button.dataset.answer));
    });
    mark();
  }

  document.getElementById('review-previous').onclick = () => { if (!busy && current) { current--; show(); reveal(); } };
  document.getElementById('review-next').onclick = () => { if (!busy && current < pairs.length - 1) { current++; show(); reveal(); } };
  buttons.forEach(button => { button.onclick = async () => {
    if (busy || !ready || !pairs.length || !mark()) return;
    busy = true;
    show();
    try {
      const response = await fetch(`/api/optional-review/${page}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code, pair_index: current, answer: button.dataset.answer, ...hashes })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      pairs[current].answer = button.dataset.answer;  // Saved; stay on this pair until Next.
      busy = false;
      show();
      message.textContent = 'Review saved.';
    } catch (error) {
      busy = false;
      show();
      message.textContent = `Save not confirmed: ${String(error.message).replace(/[\s.]+$/, '')}. Reload to check.`;
    }
  }; });

  frame.addEventListener('load', async () => {
    try {
      const response = await fetch(`/api/optional-review/${page}?code=${encodeURIComponent(code)}`);
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      pairs = result.pairs;
      hashes = { graph_sha256: result.graph_sha256, snapshot_sha256: result.snapshot_sha256 };
      current = Math.max(0, pairs.findIndex(pair => !pair.answer));
      ready = true;
      frame.contentWindow.addEventListener('scroll', show);
      frame.contentWindow.addEventListener('resize', show);
      show();
      reveal();
    } catch (error) { failure = error.message; message.textContent = failure; }
  });
  window.addEventListener('resize', show);
  document.getElementById('snapshot-zoom').addEventListener('change', show);
  if (window.ResizeObserver) new ResizeObserver(show).observe(document.getElementById('snapshot-stage'));
  frame.src = `/snapshot/${page}/view?code=${encodeURIComponent(code)}&review=1`;
})();
