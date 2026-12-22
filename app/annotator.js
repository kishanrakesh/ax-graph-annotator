/**
 * ==============================================================
 * 🧭 ACCESSIBILITY GRAPH ANNOTATOR — IMPROVED UX VERSION
 * ==============================================================
 */

window.startSnapshotAnnotator = async function (snapshotWindow) {
  const window = snapshotWindow;
  const document = window.document;
  const Node = window.Node;
  const XPathResult = window.XPathResult;
  const guided = window.guidedWalk === true;
  if (window._annotationActive) return;
  window._annotationActive = true;

  const arrows = [];
  const sources = [];
  const targets = [];
  let currentArrowIndex = -1;
  window._annotatedPairs = [];
  const boxes = new Map();
  const arrowUpdates = new Map();

  // Client rectangles and overlays share iframe CSS coordinates. The parent
  // scales them together, so neither needs a separate zoom correction.
  const refreshGeometry = () => {
    for (const [box, node] of boxes) {
      if (!box.isConnected) { boxes.delete(box); continue; }
      const rect = rectOf(node);
      Object.assign(box.style, { left: `${rect.left}px`, top: `${rect.top}px`,
        width: `${rect.width}px`, height: `${rect.height}px` });
    }
    for (const [line, update] of arrowUpdates) {
      if (line.isConnected) update();
      else arrowUpdates.delete(line);
    }
    if (currentArrowIndex >= 0) positionLabelAtArrow(arrows[currentArrowIndex]);
  };
  window.addEventListener("scroll", refreshGeometry, true); // Includes nested scrollers.
  window.addEventListener("resize", refreshGeometry);
  window.visualViewport?.addEventListener("resize", refreshGeometry);

  // --- Load existing annotations ---
  const restore = async () => {
    const existingPairs = (await window.getExistingAnnotations?.()) || [];
    console.log(`🟢 Restoring ${existingPairs.length} existing pairs...`);

    const resolveRestoreNode = (primaryXpath, fallbackXpath) => {
      let node = null;
      if (primaryXpath) {
        node = evalXPath(primaryXpath);
      }
      if (!node && fallbackXpath) {
        node = evalXPath(fallbackXpath);
      }
      return node;
    };

    for (const p of existingPairs) {
      const srcXpath = p.source;
      const tgtXpath = p.target;
      if (!srcXpath || !tgtXpath) continue;

      const srcFallbackXpath = p.graph_mapping?.source_xpath;
      const tgtFallbackXpath = p.graph_mapping?.target_xpath;
      const src = resolveRestoreNode(srcFallbackXpath, srcXpath);
      const tgt = resolveRestoreNode(tgtFallbackXpath, tgtXpath);

      if (src && tgt) {
        const line = createArrow(src, tgt);
        arrows.push({ line, pair: { source: srcXpath, target: tgtXpath }, srcEl: src, tgtEl: tgt,
          sourceId: p.graph_mapping?.source_id, targetId: p.graph_mapping?.target_id });
        if (!guided) {
          highlight(src, "dodgerblue");
          highlight(tgt, "limegreen");
        }
        window._annotatedPairs.push({ source: srcXpath, target: tgtXpath });
      } else {
        console.warn("⚠️ Skipped missing element for", p);
      }
    }

    if (arrows.length > 0) currentArrowIndex = 0;
    if (!guided) highlightCurrentArrow();
    console.log(`✅ Restored ${window._annotatedPairs.length} arrows from existing annotations.`);
  };

  // --- XPath helpers ---
  // Same numbering as the capture (app/ax_tree_fetcher.py): count same-named siblings among ALL child nodes,
  // so a text node gets ".../#text[n]" exactly as it appears in the page graph.
  const getXPath = (node) => {
    const parts = [];
    while (node && node.parentNode && node.nodeType !== Node.DOCUMENT_NODE) {
      const index = Array.from(node.parentNode.childNodes)
        .filter((sib) => sib.nodeName === node.nodeName)
        .indexOf(node) + 1;
      parts.unshift(node.nodeName.toLowerCase() + "[" + index + "]");
      node = node.parentNode;
    }
    return "/" + parts.join("/");
  };

  // "#text[n]" is the graph's notation; XPath itself spells it text()[n].
  function evalXPath(xpath) {
    try {
      const xp = xpath.replace(/#text\[(\d+)\]/g, "text()[$1]");
      return document.evaluate(xp, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
    } catch (e) {
      return null;
    }
  }

  // The text node actually under the pointer (not just the caret's nearest text), or null.
  const textNodeAtPoint = (x, y) => {
    let node = null;
    if (document.caretPositionFromPoint) {
      node = document.caretPositionFromPoint(x, y)?.offsetNode;
    } else if (document.caretRangeFromPoint) {
      node = document.caretRangeFromPoint(x, y)?.startContainer;
    }
    if (!node || node.nodeType !== Node.TEXT_NODE || !node.nodeValue.trim()) return null;
    const range = document.createRange();
    range.selectNodeContents(node);
    for (const r of range.getClientRects()) {
      if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return node;
    }
    return null;
  };

  const rectOf = (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const range = document.createRange();
      range.selectNodeContents(node);
      return range.getBoundingClientRect();
    }
    return node.getBoundingClientRect();
  };

  const elementOf = (node) => (node.nodeType === Node.TEXT_NODE ? node.parentElement : node);

  // --- Arrow creation ---
  const createArrow = (from, to) => {
    let svg = document.querySelector("#_annotationSvgLayer");
    if (!svg) {
      svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.id = "_annotationSvgLayer";
      Object.assign(svg.style, {
        position: "fixed",
        top: "0",
        left: "0",
        width: "100%",
        height: "100%",
        pointerEvents: "none",
        zIndex: "999998",
        overflow: "visible"
      });
      const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
      defs.innerHTML = `<marker id="arrowhead" markerWidth="8" markerHeight="6"
                          refX="8" refY="3" orient="auto" markerUnits="strokeWidth">
                          <polyline points="0,0 8,3 0,6"
                                    fill="none" stroke="black" stroke-width="1.5"/>
                        </marker>`;
      svg.appendChild(defs);
      document.body.appendChild(svg);
    }

    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    line.setAttribute("stroke", "black");
    line.setAttribute("stroke-width", "1.5");
    line.setAttribute("marker-end", "url(#arrowhead)");
    svg.appendChild(line);

    const update = () => {
      const r1 = rectOf(from);
      const r2 = rectOf(to);
      const x1 = r1.left + r1.width / 2;
      const y1 = r1.top + r1.height / 2;
      const x2 = r2.left + r2.width / 2;
      const y2 = r2.top + r2.height / 2;
      line.setAttribute("x1", x1);
      line.setAttribute("y1", y1);
      line.setAttribute("x2", x2);
      line.setAttribute("y2", y2);
    };
    update();
    arrowUpdates.set(line, update);
    return line;
  };

  // --- Highlight helpers ---
  const highlight = (el, color) => {
    const rect = rectOf(el);
    const div = document.createElement("div");
    Object.assign(div.style, {
      position: "fixed",
      top: `${rect.top}px`,
      left: `${rect.left}px`,
      width: `${rect.width}px`,
      height: `${rect.height}px`,
      border: `3px solid ${color}`,
      boxSizing: "border-box",
      borderRadius: "4px",
      zIndex: "999999",
      pointerEvents: "none",
      boxShadow: `0 0 10px ${color}`
    });
    div.classList.add("_annotHighlight");
    document.body.appendChild(div);
    boxes.set(div, el);
    return div;
  };

  const clearHighlights = () => {
    document.querySelectorAll("._annotHighlight").forEach(el => el.remove());
  };

  const pulseElement = (el) => {
    if (!el) return;
    const rect = rectOf(el);
    const flash = document.createElement("div");
    Object.assign(flash.style, {
      position: "fixed",
      top: `${rect.top}px`,
      left: `${rect.left}px`,
      width: `${rect.width}px`,
      height: `${rect.height}px`,
      border: "4px solid red",
      boxSizing: "border-box",
      borderRadius: "4px",
      zIndex: "1000000",
      pointerEvents: "none",
      opacity: "0.8",
      transition: "opacity 0.6s ease-out",
      boxShadow: "0 0 20px red"
    });
    document.body.appendChild(flash);
    boxes.set(flash, el);
    setTimeout(() => (flash.style.opacity = "0"), 50);
    setTimeout(() => flash.remove(), 700);
  };

  // --- Toast notifications ---
  const showToast = (message, type = "info") => {
    const toast = document.createElement("div");
    const bgColors = {
      success: "rgba(76, 175, 80, 0.95)",
      error: "rgba(244, 67, 54, 0.95)",
      warning: "rgba(255, 152, 0, 0.95)",
      info: "rgba(33, 150, 243, 0.95)"
    };
    Object.assign(toast.style, {
      position: "fixed",
      top: "80px",
      right: "20px",
      padding: "12px 20px",
      background: bgColors[type] || bgColors.info,
      color: "white",
      font: "14px sans-serif",
      borderRadius: "6px",
      zIndex: "1000002",
      boxShadow: "0 4px 12px rgba(0,0,0,0.3)",
      animation: "slideIn 0.3s ease-out",
      maxWidth: "300px"
    });
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => {
      toast.style.animation = "slideOut 0.3s ease-in";
      setTimeout(() => toast.remove(), 300);
    }, 3000);
  };
  // Server reasons end with a full stop; drop it before appending our own sentence.
  const reason = (error) => String(error?.message ?? error ?? "").replace(/[\s.]+$/, "");

  // Trusted overlay CSS also comes from the study server under the snapshot CSP.
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/static/annotation_overlay.css";
  document.head.appendChild(style);

  // --- Enhanced HUD with instructions ---
  const hud = document.createElement("div");
  Object.assign(hud.style, {
    position: "fixed",
    bottom: "20px",
    right: "20px",
    padding: "15px 20px",
    background: "rgba(0,0,0,0.85)",
    color: "white",
    font: "13px 'Segoe UI', sans-serif",
    zIndex: "1000000",
    borderRadius: "8px",
    boxShadow: "0 4px 20px rgba(0,0,0,0.5)",
    minWidth: "280px"
  });
  // The guided walk shows its counts, help and save feedback in the side panel, not in a box over the page
  // (UI and practice jury, 20 Dec 2026); the manual mode keeps its box.
  if (!guided) document.body.appendChild(hud);

  const updateHUD = () => {
    let html = `<div class="ax-overlay-0">📊 ${guided ? "Guided walk" : "Annotation Mode"}</div>`;
    html += `<div class="ax-overlay-1">`;
    html += `<span class="ax-overlay-2">● Sources: ${sources.length}</span> | `;
    html += `<span class="ax-overlay-3">● Targets: ${targets.length}</span><br>`;
    html += `<span class="ax-overlay-4">⚡ Pairs: ${window._annotatedPairs.length}</span>`;
    if (currentArrowIndex >= 0 && arrows.length) {
      html += ` | <span class="ax-overlay-5">Selected: ${currentArrowIndex + 1}/${arrows.length}</span>`;
    }
    html += `</div>`;
    html += `<div class="ax-overlay-6">`;
    html += `<strong>Controls:</strong><br>`;
    if (guided) {
      html += `Click: Save target | Click again: Remove<br>`;
      html += `Changes save immediately. Double clicks count once.<br>`;
      html += `Previous / Next: Change source | H: Help`;
    } else {
      html += `Ctrl+Click: Source | Shift+Click: Target<br>`;
      html += `Enter: Connect | ←/→: Navigate | Del: Delete<br>`;
      html += `Esc: Reset | H: Toggle Help | Q: Quit`;
    }
    html += `</div>`;
    hud.innerHTML = html;
  };

  // --- Help panel (toggle with H) ---
  const helpPanel = document.createElement("div");
  Object.assign(helpPanel.style, {
    position: "fixed",
    top: "50%",
    left: "50%",
    transform: "translate(-50%, -50%)",
    padding: "25px",
    background: "rgba(0,0,0,0.95)",
    color: "white",
    font: "14px 'Segoe UI', sans-serif",
    zIndex: "1000003",
    borderRadius: "12px",
    boxShadow: "0 8px 32px rgba(0,0,0,0.7)",
    maxWidth: "500px",
    display: "none"
  });
  // The guided walk's help is the side panel's (templates/annotate.html #walk-instructions); H there and here
  // shows or hides it. Only the manual mode has this in-page panel.
  helpPanel.innerHTML = guided ? "" : `
    <h2 class="ax-overlay-7">🧭 Annotation Tool Guide</h2>
    <div class="ax-overlay-8">
      <p><strong class="ax-overlay-2">1. Select Sources</strong><br>
      Hold <kbd>Ctrl</kbd> (or <kbd>Cmd</kbd> on Mac) and click elements you want to connect FROM.<br>
      Selected elements show a <span class="ax-overlay-2">blue border</span>.</p>
      
      <p><strong class="ax-overlay-3">2. Select Targets</strong><br>
      Hold <kbd>Shift</kbd> and click elements you want to connect TO.<br>
      Selected elements show a <span class="ax-overlay-3">green border</span>.</p>
      
      <p><strong class="ax-overlay-4">3. Create Connections</strong><br>
      Press <kbd>Enter</kbd> to connect all sources to all targets.<br>
      Arrows will appear showing the relationships.</p>
      
      <p><strong class="ax-overlay-11">4. Review & Edit</strong><br>
      <kbd>←</kbd> <kbd>→</kbd> Navigate between arrows (selected arrow turns red)<br>
      <kbd>Backspace</kbd> Delete the currently selected arrow<br>
      <kbd>Esc</kbd> Clear current source/target selections</p>
      
      <p><strong>5. Save & Exit</strong><br>
      Press <kbd>Q</kbd> to quit annotation mode.<br>
      Annotations are automatically saved.</p>
    </div>
    <p class="ax-overlay-9">
      <button id="_closeHelp" class="ax-overlay-10">Got it!</button>
    </p>
  `;
  if (!guided) {
    document.body.appendChild(helpPanel);
    document.getElementById("_closeHelp").onclick = () => {
      helpPanel.style.display = "none";
    };
  }

  const toggleHelp = () => {
    if (guided) return window.onHelpKey?.();
    helpPanel.style.display = helpPanel.style.display === "none" ? "block" : "none";
  };

  // --- Arrow index label (improved) ---
  const arrowLabel = document.createElement("div");
  Object.assign(arrowLabel.style, {
    position: "fixed",
    padding: "6px 12px",
    background: "rgba(255, 0, 0, 0.95)",
    color: "white",
    font: "bold 14px monospace",
    borderRadius: "6px",
    zIndex: "1000001",
    pointerEvents: "none",
    transform: "translate(-50%, -50%)",
    boxShadow: "0 2px 10px rgba(0,0,0,0.5)",
    border: "2px solid white"
  });
  arrowLabel.hidden = true;
  document.body.appendChild(arrowLabel);

  // --- Detail panel for selected annotation ---
  const detailPanel = document.createElement("div");
  Object.assign(detailPanel.style, {
    position: "fixed",
    bottom: "20px",
    left: "20px",
    padding: "14px 18px",
    background: "rgba(0,0,0,0.9)",
    color: "white",
    font: "12px 'SF Mono', 'Consolas', 'Menlo', monospace",
    zIndex: "1000001",
    borderRadius: "8px",
    boxShadow: "0 4px 20px rgba(0,0,0,0.5)",
    maxWidth: "480px",
    maxHeight: "260px",
    overflowY: "auto",
    display: "none",
    lineHeight: "1.5",
    wordBreak: "break-all"
  });
  document.body.appendChild(detailPanel);

  const describeElement = (el) => {
    if (!el) return "(element not found)";
    if (el.nodeType === Node.TEXT_NODE) return `text "${el.nodeValue.trim().slice(0, 80)}"`;
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute("role") || "";
    const ariaLabel = el.getAttribute("aria-label") || "";
    const text = (el.textContent || "").trim().slice(0, 80);
    let desc = `<${tag}`;
    if (el.id) desc += `#${el.id}`;
    if (el.className && typeof el.className === "string") {
      const cls = el.className.trim().split(/\s+/).slice(0, 3).join(".");
      if (cls) desc += `.${cls}`;
    }
    desc += `>`;
    const parts = [desc];
    if (role) parts.push(`role="${role}"`);
    if (ariaLabel) parts.push(`aria-label="${ariaLabel}"`);
    if (text) parts.push(`"${text.length >= 80 ? text + '…' : text}"`);
    return parts.join("  ");
  };

  const updateDetailPanel = (arrowObj) => {
    if (!arrowObj) {
      detailPanel.style.display = "none";
      return;
    }
    const { pair, srcEl, tgtEl } = arrowObj;
    const srcDesc = describeElement(srcEl);
    const tgtDesc = describeElement(tgtEl);
    detailPanel.innerHTML = `
      <div class="ax-overlay-12">
        🔍 Annotation ${currentArrowIndex + 1} / ${arrows.length}
      </div>
      <div class="ax-overlay-13">
        <div class="ax-overlay-14">⬤ Source</div>
        <div class="ax-overlay-15">${srcDesc}</div>
        <div class="ax-overlay-16">${pair.source}</div>
      </div>
      <div>
        <div class="ax-overlay-17">⬤ Target</div>
        <div class="ax-overlay-18">${tgtDesc}</div>
        <div class="ax-overlay-16">${pair.target}</div>
      </div>
    `;
    detailPanel.style.display = "block";
  };

  const positionLabelAtArrow = (arrowObj) => {
    if (!arrowObj) {
      arrowLabel.hidden = true;
      return;
    }
    const l = arrowObj.line;
    const x1 = parseFloat(l.getAttribute("x1"));
    const y1 = parseFloat(l.getAttribute("y1"));
    const x2 = parseFloat(l.getAttribute("x2"));
    const y2 = parseFloat(l.getAttribute("y2"));
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    arrowLabel.style.left = `${mx}px`;
    arrowLabel.style.top = `${my}px`;
    arrowLabel.hidden = false;
    arrowLabel.innerText = `${currentArrowIndex + 1}/${arrows.length}`;
  };

  const highlightCurrentArrow = () => {
    arrows.forEach((a, i) => {
      a.line.setAttribute("stroke", i === currentArrowIndex ? "red" : "black");
      a.line.setAttribute("stroke-width", i === currentArrowIndex ? "3" : "1.5");
    });
    if (currentArrowIndex >= 0 && arrows[currentArrowIndex]) {
      const arrowObj = arrows[currentArrowIndex];
      const { srcEl, tgtEl } = arrowObj;
      pulseElement(srcEl);
      pulseElement(tgtEl);
      positionLabelAtArrow(arrowObj);
      updateDetailPanel(arrowObj);
      // Scroll so both source and target are roughly visible
      elementOf(srcEl).scrollIntoView({ behavior: "smooth", block: "center" });
    } else {
      arrowLabel.hidden = true;
      updateDetailPanel(null);
    }
    updateHUD();
  };

  updateHUD();

  // --- Click logic ---
  // A target click on text means that text; anything else means the element. The server decides which
  // graph node that is (or refuses it), and the highlight shows exactly that node: what you see is saved.
  const describeResolved = (r) => (r.name ? `${r.role} "${r.name.trim().slice(0, 60)}"` : r.role || "element");
  // Bumped whenever the selection is reset (Escape, Enter). A resolution that comes back after a reset belongs
  // to a selection that no longer exists and is dropped (Codex review, 20 Oct: it used to leak into the next pair).
  let selectionGen = 0;
  let saving = false;
  let lastGuidedClick = null;
  // The approved refusal for a click the graph can't place in the saved page (click_resolution.REFUSE_NO_GRAPH_MATCH).
  const NO_GRAPH_MATCH = "This spot can't be saved. Try clicking directly on the part you mean.";

  function isCurrentSource(arrow) {
    const source = sources[0];
    return source && (arrow.sourceId ? arrow.sourceId === source.nodeId : arrow.srcEl === source.el);
  }

  function paintGuidedTargets() {
    clearHighlights();
    targets.length = 0;
    if (sources[0]) highlight(sources[0].el, "dodgerblue");
    for (const arrow of arrows.filter(isCurrentSource)) {
      targets.push({ el: arrow.tgtEl, xpath: arrow.pair.target, nodeId: arrow.targetId });
      highlight(arrow.tgtEl, "limegreen");
    }
    updateHUD();
  }

  // The checklist selects one resolved widget; targets remain open-ended.
  window.selectGuidedSource = (source) => {
    selectionGen++;
    sources.length = 0;
    targets.length = 0;
    clearHighlights();
    const el = evalXPath(source.xpath);
    if (!el) throw new Error("This source is missing from the saved page. Please report it.");
    sources.push({ el, xpath: source.xpath, text: null, nodeId: source.node_id });
    if (guided) paintGuidedTargets();
    else highlight(el, "dodgerblue");
    elementOf(el).scrollIntoView({ block: "center" });
    updateHUD();
  };

  async function toggleGuidedTarget(e) {
    const source = sources[0];
    if (!source) return;
    if (window.firstPassLocked) {  // The server refuses it too.
      showToast(`⛔ ${window.firstPassLocked}`, "error");
      return;
    }
    const clickedAt = window.performance.now();
    const textNode = textNodeAtPoint(e.clientX, e.clientY);
    const clicked = textNode || e.target;
    const xpath = getXPath(clicked);
    const text = textNode ? textNode.nodeValue : null;
    const gen = selectionGen;
    saving = true;
    window.annotationBusy = true;
    window.onSavingChanged?.(true);  // the side panel says "Saving…" until the checklist has refreshed
    let acknowledged = false;  // The server confirmed the save or removal.
    let confirmed = "";  // The success pop-up, shown once the checklist is ready (UI and practice jury, 20 Dec 2026).
    try {
      let res = { ok: true, node_id: xpath, xpath, role: "", name: text || "" };
      try {
        if (window.resolveNode) res = await window.resolveNode(xpath, "target", text);
      } catch (error) {
        showToast(`Could not resolve this click: ${error.message}`, "error");
        return;
      }
      if (gen !== selectionGen) return;
      if (!res.ok) {
        showToast(`⛔ ${res.reason}`, "error");
        return;
      }
      // Compare resolved graph nodes, so different descendants of one target
      // still count as the same element. Exactly 400 ms permits a new toggle.
      if (lastGuidedClick?.source === source.nodeId && lastGuidedClick.target === res.node_id
          && clickedAt - lastGuidedClick.at < 400) return;
      lastGuidedClick = { source: source.nodeId, target: res.node_id, at: clickedAt };
      // The element the graph's address for this node finds in the saved page. None: the click is refused below
      // (it used to fall back to the clicked element, which may not be the node that would be saved).
      const shown = res.xpath ? evalXPath(res.xpath) : null;
      const index = arrows.findIndex(arrow => isCurrentSource(arrow)
        && (arrow.targetId ? arrow.targetId === res.node_id : arrow.tgtEl === shown));
      if (index >= 0) {
        const { line, pair } = arrows[index];
        const result = await window.deleteAnnotation(pair.source, pair.target);
        if (!result?.success) throw new Error(result?.error || result?.message || "No acknowledgement");
        acknowledged = true;
        arrows.splice(index, 1);
        window._annotatedPairs.splice(index, 1);
        line.remove();
        arrowUpdates.delete(line);
        confirmed = `Removed target: ${describeResolved(res)}`;
      } else {
        if (source.nodeId === res.node_id) {
          showToast("⛔ The source and the target are the same element.", "error");
          return;
        }
        if (!shown) {
          // Fail closed (launch build, 22 Dec 2026): save nothing and draw no border.
          showToast(`⛔ ${NO_GRAPH_MATCH}`, "error");
          return;
        }
        const result = await window.storeAnnotation(source.xpath, xpath, source.text, text);
        if (!result?.success) throw new Error(result?.error || "No acknowledgement");
        acknowledged = true;
        const annotation = result.annotation || { source: source.xpath, target: xpath };
        const pair = { source: annotation.source, target: annotation.target };
        window._annotatedPairs.push(pair);
        arrows.push({ line: createArrow(source.el, shown), pair, srcEl: source.el, tgtEl: shown,
          sourceId: source.nodeId, targetId: res.node_id });
        confirmed = `✅ Target: ${describeResolved(res)}`;
      }
      paintGuidedTargets();
      if (window.onAnnotationsChanged) await window.onAnnotationsChanged();
      showToast(confirmed, "success");
    } catch (error) {
      showToast(acknowledged ? "Saved, but the checklist didn't refresh. Reload to check."
        : `Save not confirmed: ${reason(error)}. Reload to check.`, "error");
    } finally {
      saving = false;
      window.annotationBusy = false;
      window.onSavingChanged?.(false);
    }
  }

  document.addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (saving || window.walkBusy) return;
    if (guided) {
      if (e.button != null && e.button !== 0) return;
      if ([hud, helpPanel, detailPanel, arrowLabel].some(panel => panel === e.target || panel.contains?.(e.target))) return;
      return toggleGuidedTarget(e);
    }
    const kind = e.ctrlKey || e.metaKey ? "source" : e.shiftKey ? "target" : null;
    if (!kind) {
      showToast("Use Ctrl+Click (source) or Shift+Click (target)", "warning");
      return;
    }
    const textNode = kind === "target" ? textNodeAtPoint(e.clientX, e.clientY) : null;
    const clicked = textNode || e.target;
    const xpath = getXPath(clicked);
    const text = textNode ? textNode.nodeValue : null;

    // Without the server (local Playwright mode) there is no graph to check against: keep the raw click.
    let res = { ok: true, node_id: xpath, xpath, role: "", name: text || "" };
    const gen = selectionGen;
    try {
      if (window.resolveNode) res = await window.resolveNode(xpath, kind, text);
    } catch (error) {
      showToast(`Could not resolve this click: ${error.message}`, "error");
      return;
    }
    if (gen !== selectionGen) return;
    if (!res.ok) {
      showToast(`⛔ ${res.reason}`, "error");
      return;
    }
    if (kind === "source" && window.onGuidedSourceSelected) {
      try { await window.onGuidedSourceSelected(res.node_id); }
      catch (error) { showToast(error.message, "error"); }
      return;
    }
    const list = kind === "source" ? sources : targets;
    if (list.some((s) => s.nodeId === res.node_id)) {
      showToast(`ℹ️ ${kind === "source" ? "Source" : "Target"} already selected`, "info");
      return;
    }
    const shown = (res.xpath && evalXPath(res.xpath)) || clicked;
    list.push({ el: shown, xpath, text, nodeId: res.node_id });
    highlight(shown, kind === "source" ? "dodgerblue" : "limegreen");
    showToast(`✅ ${kind === "source" ? "Source" : "Target"}: ${describeResolved(res)}`, "success");
    updateHUD();
  });
  document.addEventListener("submit", event => event.preventDefault(), true);
  document.addEventListener("auxclick", event => event.preventDefault(), true);

  // --- Keyboard shortcuts ---
  document.addEventListener("keydown", async (e) => {
    if (saving || window.walkBusy) { e.preventDefault(); return; }
    if (guided) {
      // Keep activation defaults inert and the walk's source intact. Native
      // scrolling, focus and browser shortcuts still work; review is in the parent.
      if (e.key.toLowerCase() === "h" && !e.ctrlKey && !e.metaKey && !e.altKey) toggleHelp();
      if (["Enter", " ", "Backspace"].includes(e.key)) e.preventDefault();
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      if (saving) return;
      if (sources.length === 0 || targets.length === 0) {
        showToast("⚠️ Need both sources and targets to connect", "warning");
        return;
      }
      let count = 0;
      let failed = false;
      saving = true;
      window.annotationBusy = true;
      try {
        for (const src of sources) {
          for (const tgt of targets) {
            let pair = { source: src.xpath, target: tgt.xpath };
            if (src.nodeId === tgt.nodeId) {
              showToast("⛔ The source and the target are the same element.", "error");
              failed = true;
              continue;
            }
            let result = { success: true };
            if (window.storeAnnotation) {
              result = await window.storeAnnotation(pair.source, pair.target, src.text, tgt.text);
            }

            if (!result || !result.success) {
              console.error("❌ Failed to save annotation:", pair, result?.error);
              showToast(`❌ Not saved: ${result?.error || "No acknowledgement. Retry or reload to check."}`, "error");
              failed = true;
              continue;
            }
            if (result.annotation) pair = { source: result.annotation.source, target: result.annotation.target };
            if (window._annotatedPairs.some(p => p.source === pair.source && p.target === pair.target)) continue;

            window._annotatedPairs.push(pair);
            const line = createArrow(src.el, tgt.el);
            arrows.push({ line, pair, srcEl: src.el, tgtEl: tgt.el });
            count++;
          }
        }
        currentArrowIndex = arrows.length - 1;
        highlightCurrentArrow();
        if (failed) return; // Keep selections so a lost acknowledgement can be retried.
        clearHighlights();
        selectionGen++;
        sources.length = 0;
        targets.length = 0;
        showToast(`✅ Created ${count} connection(s)`, "success");
        updateHUD();
        if (window.onAnnotationsChanged) await window.onAnnotationsChanged();
      } catch (error) {
        showToast(`Not saved: ${reason(error)}. Retry or reload to check.`, "error");
      } finally {
        saving = false;
        window.annotationBusy = false;
      }
    }

    if (e.key === "ArrowLeft" && arrows.length > 0) {
      currentArrowIndex = (currentArrowIndex - 1 + arrows.length) % arrows.length;
      highlightCurrentArrow();
    }

    if (e.key === "ArrowRight" && arrows.length > 0) {
      currentArrowIndex = (currentArrowIndex + 1) % arrows.length;
      highlightCurrentArrow();
    }

    if (e.key === "Backspace" && arrows.length > 0) {
      e.preventDefault();
      if (saving) return;
      saving = true;
      window.annotationBusy = true;
      try {
        const { line, pair } = arrows[currentArrowIndex];
        const result = window.deleteAnnotation ? await window.deleteAnnotation(pair.source, pair.target) : { success: true };
        if (!result?.success) {
          showToast(`Not deleted: ${result?.error || result?.message || "No acknowledgement. Reload to check."}`, "error");
          return;
        }
        arrows.splice(currentArrowIndex, 1);
        line.remove();
        window._annotatedPairs.splice(currentArrowIndex, 1);
        currentArrowIndex = Math.min(currentArrowIndex, arrows.length - 1);
        highlightCurrentArrow();
        showToast("🗑️ Deleted connection", "error");
        console.log("🗑️ Deleted pair:", pair);
        if (window.onAnnotationsChanged) await window.onAnnotationsChanged();
        updateHUD();
      } catch (error) {
        showToast(`Not deleted: ${reason(error)}. Reload to check.`, "error");
      } finally {
        saving = false;
        window.annotationBusy = false;
      }
    }

    if (e.key === "Escape") {
      selectionGen++;
      sources.length = 0;
      targets.length = 0;
      clearHighlights();
      currentArrowIndex = arrows.length > 0 ? arrows.length - 1 : -1;
      updateDetailPanel(null);
      showToast("⛔ Selection cleared", "info");
      console.log("⛔ Selection reset.");
      updateHUD();
    }

    if (e.key.toLowerCase() === "h") {
      toggleHelp();
    }

    if (e.key.toLowerCase() === "q") {
      window._annotationActive = false;
      arrows.forEach(a => a.line.remove());
      clearHighlights();
      hud.remove();
      arrowLabel.remove();
      helpPanel.remove();
      detailPanel.remove();
      showToast("🛑 Annotation mode exited", "info");
      console.log("🛑 Annotation mode exited.");
    }
  });

  // Show welcome message (the manual mode only: the guided walk opens with its side panel, no pop-up)
  await restore();
  if (!guided) showToast("🎯 Annotation mode activated! Press H for help", "success");
  console.log("🟢 Annotation mode ON. Press 'H' for help.");
};
