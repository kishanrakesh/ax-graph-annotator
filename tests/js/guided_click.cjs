// Execute the production annotator, without a browser or server. This small
// stand-in deliberately does not claim to verify hit testing or navigation.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');
const scenario = process.argv[3];
const listeners = {}, ids = {};
function element(name) {
  return { nodeType: 1, nodeName: name.toUpperCase(), tagName: name.toUpperCase(),
    style: {}, childNodes: [], attributes: {}, textContent: '', isConnected: true,
    classes: new Set(), classList: { add() {} },
    appendChild(el) { this.childNodes.push(el); el.parentNode = this; return el; },
    remove() { this.isConnected = false; }, scrollIntoView() {},
    setAttribute(k, v) { this.attributes[k] = String(v); },
    getAttribute(k) { return this.attributes[k] || ''; },
    getBoundingClientRect() { return { left: this.left || 20, top: 30, width: 60, height: 20 }; }
  };
}
const body = element('body'), source = element('button'), target = element('p');
const resolved = element('span'); resolved.left = 200;
body.appendChild(source); body.appendChild(target); target.appendChild(resolved);
const document = {
  body, head: element('head'), createElement: element,
  createElementNS(ns, name) { return element(name); },
  getElementById(id) { return ids[id] ||= element('div'); },
  querySelector() { return null; },
  querySelectorAll(selector) {
    return selector === '._annotHighlight'
      ? body.childNodes.filter(el => el.isConnected && el.style.border?.startsWith('3px solid')) : [];
  },
  evaluate(xpath) { return { singleNodeValue: xpath.includes('button') || xpath === '/source'
    ? source : xpath === '/resolved' ? resolved : target }; },
  addEventListener(name, fn) { listeners[name] = fn; }
};
let clock = 1000, saves = [], deletes = [], changed = 0, jumps = 0, release;
// The side panel's hooks (20 Dec 2026): its "Saving…" line and its help.
let savingStates = [], helpKeys = 0, successAtRefresh = null;
let failSave = scenario === 'save_failure', failDelete = scenario === 'delete_failure';
const restored = { source: '/raw-source', target: '/raw-target',
  graph_mapping: { source_xpath: '/source', target_xpath: '/resolved', source_id: 'source', target_id: 'target' } };
const window = {
  guidedWalk: scenario !== 'manual', document, Node: { TEXT_NODE: 3, DOCUMENT_NODE: 9 },
  XPathResult: { FIRST_ORDERED_NODE_TYPE: 9 }, performance: { now: () => clock },
  addEventListener() {},
  getExistingAnnotations: async () => ['restored', 'keys'].includes(scenario) ? [restored] : [],
  resolveNode: async (xpath, kind) => scenario === 'refused'
    ? { ok: false, reason: 'No graph node for this click.' }
    : { ok: true, node_id: kind === 'source' ? 'source' : 'target',
        xpath: kind === 'source' ? '/source' : '/resolved', role: 'statictext', name: 'Label' },
  storeAnnotation: async (...args) => {
    saves.push(args);
    if (scenario === 'busy') await new Promise(resolve => { release = resolve; });
    if (failSave) return { success: false, error: 'Connection lost' };
    if (scenario === 'reason_full_stop') return { success: false, error: 'A valid study code is required.' };
    return { success: true, annotation: { source: args[0], target: args[1], graph_mapping: restored.graph_mapping } };
  },
  deleteAnnotation: async (...args) => { deletes.push(args); return { success: !failDelete, error: 'Connection lost' }; },
  onSavingChanged(busy) { savingStates.push(busy); },
  onHelpKey() { helpKeys++; },
  onAnnotationsChanged: async () => {
    changed++;
    successAtRefresh = body.childNodes.some(el => el.textContent?.startsWith('✅'));
    if (scenario === 'refresh_failure') throw new TypeError('Failed to fetch');
  },
  onGuidedSourceSelected: async () => { jumps++; }
};
vm.runInNewContext(fs.readFileSync(process.argv[2], 'utf8'), {
  window, setTimeout() {}, console: { log() {}, warn() {}, error() {} }
});
function click(extra = {}) {
  const event = { button: 0, target, clientX: 0, clientY: 0,
    preventDefault() { this.prevented = true; }, stopPropagation() {}, ...extra };
  const done = listeners.click(event);
  assert.equal(event.prevented, true, 'Captured page click defaults are blocked');
  return done;
}
function key(key) { return listeners.keydown({ key, preventDefault() {} }); }
function green() { return document.querySelectorAll('._annotHighlight').filter(el => el.style.border.includes('limegreen')); }
function toast(text) { return body.childNodes.some(el => el.textContent === text); }
const NOT_CONFIRMED = 'Save not confirmed: Connection lost. Reload to check.';
const NOT_REFRESHED = "Saved, but the checklist didn't refresh. Reload to check.";
async function saved() {
  await click();
  assert.equal(saves.length, 1, 'A plain click immediately saves through storeAnnotation');
  assert.equal(window._annotatedPairs.length, 1, 'The acknowledged target is saved without Enter');
  assert.equal(green().length, 1, 'The saved target stays highlighted');
}
(async () => {
  await window.startSnapshotAnnotator(window);
  window.selectGuidedSource({ xpath: '/source', node_id: 'source' });
  const help = body.childNodes.find(el => el.innerHTML?.includes('id="_closeHelp"'));
  const hud = body.childNodes.find(el => el.innerHTML?.includes('<strong>Controls:</strong>'));
  if (scenario === 'plain') {
    // The guided walk's help, counts and save feedback are in the side panel (UI and practice jury, 20 Dec 2026).
    assert.equal(help, undefined, 'The guided walk adds no help panel to the page');
    assert.equal(hud, undefined, 'The guided walk adds no box over the page');
    assert(!body.childNodes.some(el => el.textContent?.startsWith('🎯')), 'No pop-up when the walk opens');
    await key('h');
    assert.equal(helpKeys, 1, 'H shows or hides the side panel help');
  }
  if (scenario === 'manual') {
    assert(help.innerHTML.includes('<kbd>Ctrl</kbd>') && help.innerHTML.includes('<kbd>Enter</kbd>'), 'Keep manual help');
    assert(hud.innerHTML.includes('Ctrl+Click: Source | Shift+Click: Target'), 'Keep manual HUD');
    delete window.onGuidedSourceSelected;
    await click(); assert.equal(saves.length, 0, 'Manual plain click stays inert');
    await click({ shiftKey: true }); assert.equal(saves.length, 0);
    await key('Enter'); assert.equal(saves.length, 1, 'Manual Shift selection still needs Enter');
  } else if (['control', 'meta', 'shift'].includes(scenario)) {
    await click({ [ { control: 'ctrlKey', meta: 'metaKey', shift: 'shiftKey' }[scenario] ]: true });
    assert.equal(saves.length, 1, 'Every modifier click immediately saves a target');
    assert.equal(jumps, 0, 'Page clicks never select another guided source');
  } else if (scenario === 'refused') {
    await click(); assert.equal(saves.length, 0);
    assert(body.childNodes.some(el => el.textContent === '⛔ No graph node for this click.'), 'Keep unresolved-click feedback');
  } else if (scenario === 'restored' || scenario === 'keys') {
    assert.equal(green().length, 1, 'Restore highlights saved targets of the current source');
    if (scenario === 'keys') {
      for (const k of ['Enter', 'Escape', 'Backspace', 'ArrowLeft', 'ArrowRight', 'q']) await key(k);
      for (const k of ['ArrowDown', 'PageDown', 'Tab']) {
        let prevented = false;
        await listeners.keydown({ key: k, preventDefault() { prevented = true; } });
        assert.equal(prevented, false, 'Keep native scrolling and focus');
      }
      assert.equal(deletes.length, 0, 'Walk keys cannot delete saved arrows');
      assert.equal(window._annotationActive, true, 'The walk keeps its current source active');
      assert.equal(green().length, 1);
    }
    await click(); assert.equal(deletes.length, 1, 'Click removes a restored saved target');
    assert.deepEqual(deletes[0], ['/raw-source', '/raw-target'], 'Delete uses stored raw endpoints even when resolution differs');
    assert.equal(green().length, 0);
  } else if (scenario === 'save_failure') {
    await click(); assert.equal(saves.length, 1);
    assert.equal(green().length, 0, 'A failed save must not appear saved');
    assert.equal(window._annotatedPairs.length, 0);
    assert(toast(NOT_CONFIRMED), 'An unacknowledged save says it is not confirmed');
    assert(!toast(NOT_REFRESHED));
    failSave = false; clock += 401; await click();
    assert.equal(window._annotatedPairs.length, 1, 'A failed save can be retried');
  } else if (scenario === 'reason_full_stop') {
    await click(); assert.equal(window._annotatedPairs.length, 0);
    assert(toast('Save not confirmed: A valid study code is required. Reload to check.'), 'One full stop after the reason');
  } else if (scenario === 'refresh_failure') {
    await click(); assert.equal(saves.length, 1);
    assert.equal(window._annotatedPairs.length, 1, 'An acknowledged save stays saved when the refresh fails');
    assert.equal(green().length, 1);
    assert(toast(NOT_REFRESHED), 'Only the checklist refresh failed');
    assert(!body.childNodes.some(el => el.textContent.startsWith('Save not confirmed')));
  } else if (scenario === 'busy') {
    const first = click(); await new Promise(setImmediate);
    assert.equal(window.annotationBusy, true, 'Lock the walk through resolution and persistence');
    clock += 500; await click();
    assert.equal(saves.length, 1, 'A pending save must not race a second toggle');
    release(); await first; assert.equal(window.annotationBusy, false);
  } else if (scenario === 'inert') {
    await saved();
    for (const name of ['submit', 'auxclick']) {
      let prevented = false; listeners[name]({ preventDefault() { prevented = true; } });
      assert(prevented, name + ' defaults are blocked');
    }
  } else {
    await saved();
    if (scenario === 'plain') {
      assert.equal(changed, 1, 'Walk counts refresh after save');
      assert.deepEqual(savingStates, [true, false], 'The side panel says Saving… for the whole save');
      assert.equal(successAtRefresh, false, 'No success pop-up while the checklist is still refreshing');
      assert(body.childNodes.some(el => el.textContent?.startsWith('✅ Target:')), 'The success pop-up once the checklist is ready');
    }
    if (scenario === 'resolved') {
      assert.equal(green()[0].style.left, '200px', 'Highlight the resolved node, not the raw click');
      window.selectGuidedSource({ xpath: '/elsewhere', node_id: 'other' });
      assert.equal(green().length, 0, 'Other sources do not inherit this target highlight');
      window.selectGuidedSource({ xpath: '/source', node_id: 'source' });
      assert.equal(green().length, 1, 'Returning restores this source target highlight');
    }
    if (['remove', 'double', 'boundary', 'delete_failure'].includes(scenario)) {
      clock += scenario === 'double' ? 399 : scenario === 'boundary' ? 400 : 401;
      await click();
      if (scenario === 'double') {
        assert.equal(deletes.length, 0, 'Ignore a second click inside 400 ms');
        assert.equal(window._annotatedPairs.length, 1);
      } else if (scenario === 'delete_failure') {
        assert.equal(deletes.length, 1); assert.equal(green().length, 1);
        assert.equal(window._annotatedPairs.length, 1, 'Keep target on failed delete');
        assert(toast(NOT_CONFIRMED), 'An unacknowledged removal says it is not confirmed');
        failDelete = false; clock += 401; await click();
        assert.equal(window._annotatedPairs.length, 0);
      } else {
        assert.equal(deletes.length, 1, 'A later click persists removal');
        assert.equal(window._annotatedPairs.length, 0); assert.equal(green().length, 0);
        assert.equal(changed, 2, 'Walk counts refresh after removal');
      }
    }
  }
})().catch(error => { process.stderr.write(String(error.stack)); process.exitCode = 1; });
