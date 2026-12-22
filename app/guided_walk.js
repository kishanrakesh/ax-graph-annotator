// Controls live outside the captured page, so page CSS cannot hide the checklist.
(function () {
  const frame = document.getElementById("snapshot-frame");
  const panel = document.getElementById("walk-panel");
  const page = panel.dataset.snapshot;
  let sources = [];
  let current = 0;
  let hashes = {};
  let code = "";
  try { code = localStorage.getItem("study_code") || ""; } catch (error) {}
  let changing = false;
  // Once the optional review has shown its pairs, this page's answers are final; the server refuses every change.
  let locked = false;
  // Study pages, and the practice page that teaches completing, ask for every answer before Complete page.
  let promptsCompletion = true;
  // Design D (Kishan, 22 Dec 2026, from Codex's answer-buttons audit): an answer is available only when the server
  // would accept it for the element's saved count, as the server last reported it.
  const ANSWERS = [["targets", "walk-answer-targets"], ["none", "walk-answer-none"], ["unsure", "walk-answer-unsure"]];
  // Server reasons end with a full stop; drop it before appending our own sentence.
  const reason = (error) => String(error?.message ?? error ?? "").replace(/[\s.]+$/, "");
  // Practice pages: checkpoints their saved state can't show (app/practice.py EVENTS), kept in this browser only.
  let isPractice = false;
  let onLeave = null;
  const eventsKey = `practice-events:${code}:${page}`;
  function practiceEvents() {
    try { return JSON.parse(localStorage.getItem(eventsKey) || "[]"); } catch (error) { return []; }
  }
  function addPracticeEvents(names, forget = []) {
    const events = [...new Set([...practiceEvents(), ...names])].filter(name => !forget.includes(name));
    try { localStorage.setItem(eventsKey, JSON.stringify(events)); } catch (error) {}
  }

  // From a click until the checklist has refreshed, the side panel says "Saving…" and its buttons dim: a click
  // there is ignored until then (UI and practice jury, 20 Dec 2026: a save's pop-up used to show while Next
  // still silently ignored clicks). Called by the walk's own changes and by the page's (annotator.js).
  function setSaving(busy) {
    panel.setAttribute?.("aria-busy", busy ? "true" : "false");
    document.getElementById("walk-saving").textContent = busy ? "Saving…" : "";
  }

  // Help sits in the side panel, under Complete page; the button and the H key show or hide it, on the page or in
  // the panel. Shown, it scrolls into view.
  function toggleHelp() {
    const help = document.getElementById("walk-instructions");
    const button = document.getElementById("help-toggle");
    help.hidden = !help.hidden;
    button.setAttribute("aria-expanded", help.hidden ? "false" : "true");
    button.textContent = help.hidden ? "Show help" : "Hide help";
    if (!help.hidden) help.scrollIntoView?.({ block: "nearest" });
  }
  document.getElementById("help-toggle").onclick = toggleHelp;
  document.addEventListener?.("keydown", (event) => {
    if (event.key?.toLowerCase() !== "h" || event.ctrlKey || event.metaKey || event.altKey) return;
    if (["INPUT", "SELECT", "TEXTAREA"].includes(event.target?.tagName)) return;
    toggleHelp();
  });

  async function perform(action) {
    if (changing || frame.contentWindow.annotationBusy) return;
    changing = true;
    frame.contentWindow.walkBusy = true;
    setSaving(true);
    let saved = false;  // Set once the server confirms the save; later failures are refreshes.
    try { await action(() => { saved = true; }); }
    catch (error) {
      document.getElementById("walk-message").textContent = error?.plain ? error.message : saved
        ? "Saved, but the checklist didn't refresh. Reload to check."
        : `Save not confirmed: ${reason(error)}. Reload to check.`;
    } finally {
      changing = false;
      frame.contentWindow.walkBusy = false;
      setSaving(false);
    }
  }

  // opened: the page's own (re)load, which judges Practice 5's return (app/practice.py); later loads are refreshes.
  async function load(opened = false) {
    const events = practiceEvents();
    const query = (events.length ? `&events=${encodeURIComponent(events.join(","))}` : "") + (opened ? "&opened=1" : "");
    const response = await fetch(`/api/walk/${page}?code=${encodeURIComponent(code)}${query}`);
    const walk = await response.json();
    if (!response.ok) throw new Error(walk.error);
    isPractice = Boolean(walk.practice);
    const check = walk.practice_check;
    if (check) {
      if (check.record?.length || check.forget?.length) addPracticeEvents(check.record || [], check.forget || []);
      onLeave = check.on_leave || null;
      showPractice(check);
    }
    sources = walk.sources;
    hashes = { graph_sha256: walk.graph_sha256, snapshot_sha256: walk.snapshot_sha256 };
    locked = Boolean(walk.first_pass_locked);
    frame.contentWindow.firstPassLocked = walk.locked_notice || null;
    promptsCompletion = !(check && !check.teaches_completion);
    current = Math.max(0, sources.findIndex(s => s.node_id === walk.current_source));
    document.getElementById("walk-progress").textContent = `${walk.reviewed} of ${walk.total} reviewed`;
    document.getElementById("walk-complete").disabled = locked || !walk.total || walk.reviewed !== walk.total || walk.completed;
    document.getElementById("walk-message").textContent = locked ? walk.locked_notice : walk.completed
      ? (walk.practice ? "Page completed for practice. You can return to edit it." : walk.counted ? "Page completed and counted. You can return to edit it."
        : "Page completed. The first three completions already fill this page.")
      // The completion prompt belongs to the practice page that teaches completing (Practice 4).
      : promptsCompletion ? "Review every source, then complete the page." : "";
    document.getElementById("return-notice").textContent = walk.return_notice || "";
    document.getElementById("return-notice").hidden = !walk.return_notice;
    document.getElementById("review-notice").textContent = walk.review_notice || "";
    document.getElementById("review-notice").hidden = !walk.review_notice;
    document.getElementById("optional-review-link").hidden = !walk.review_available;
  }

  async function choose(index) {
    if (!sources[index]) return;
    if (locked) { current = index; show(); return; }  // Look around; the saved position is final too.
    return perform(async (acknowledge) => {
      const response = await fetch(`/api/walk/${page}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, current_source: sources[index].node_id, ...hashes })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      acknowledge();
      current = index;
      if (isPractice) await load();  // The practice check depends on the source being asked about.
      show();
    });
  }

  // The practice page's result, from the server's check of the saved work (app/practice.py).
  function showPractice(check) {
    const box = document.getElementById("practice-result");
    if (!box) return;
    const items = document.getElementById("practice-items");
    items.replaceChildren();
    for (const item of check.items) {
      const li = document.createElement("li");
      li.className = item.done ? "done" : "not-yet";
      const label = document.createElement("span");
      label.className = "label";
      label.textContent = item.done ? "Done" : "Not yet";
      const text = document.createElement("span");
      text.textContent = item.text;
      li.appendChild(label);
      li.appendChild(text);
      items.appendChild(li);
    }
    const notes = document.getElementById("practice-notes");
    notes.replaceChildren();
    for (const line of [...check.notes, ...(check.summary ? [check.summary] : [])]) {
      const p = document.createElement("p");
      p.textContent = line;
      notes.appendChild(p);
    }
    box.hidden = false;
  }

  document.getElementById("back-to-list").onclick = () => { if (onLeave) addPracticeEvents([onLeave]); };

  function show() {
    const source = sources[current];
    document.getElementById("walk-position").textContent = sources.length
      ? `Source ${current + 1} of ${sources.length}` : "This page has no visible sources.";
    document.getElementById("walk-source").textContent = source
      ? `${source.role}: ${source.name || "(unnamed)"}` : "";
    document.getElementById("walk-previous").disabled = current === 0;
    document.getElementById("walk-next").disabled = current >= sources.length - 1;
    document.getElementById("walk-state").textContent = source
      ? `${source.state}; ${source.target_count} saved targets` : "";
    // "Targets reviewed" once the element has a saved part; "None" and "Unsure" while it has none. "Unfinished"
    // stays available, as before; nothing is available on a locked page.
    const saved = source?.target_count ?? 0;
    for (const [state, id] of ANSWERS) {
      document.getElementById(id).disabled = locked || !source || (state === "targets" ? saved === 0 : saved > 0);
    }
    document.getElementById("walk-unfinished").disabled = locked || !source;
    // At the last element, the earlier elements that still have no answer, and where to find them.
    const missing = promptsCompletion && !locked && source && current === sources.length - 1
      ? sources.slice(0, -1).filter(item => item.state === "unfinished").length : 0;
    const remaining = document.getElementById("walk-remaining");
    remaining.textContent = missing === 1 ? "1 element still needs an answer. Use the checklist to return to it."
      : missing ? `${missing} elements still need an answer. Use the checklist to return to them.` : "";
    remaining.hidden = !missing;
    const checklist = document.getElementById("walk-checklist");
    checklist.replaceChildren();
    sources.forEach((item, index) => {
      const li = document.createElement("li");
      const button = document.createElement("button");
      button.textContent = `${index + 1}. ${item.name || item.role + " (unnamed)"} — ${item.state}`;
      button.setAttribute("aria-current", index === current ? "step" : "false");
      button.onclick = () => choose(index);
      li.appendChild(button);
      checklist.appendChild(li);
    });
    if (source) frame.contentWindow.selectGuidedSource(source);
  }

  document.getElementById("walk-previous").onclick = () => choose(current - 1);
  document.getElementById("walk-next").onclick = () => choose(current + 1);
  document.getElementById("walk-complete").onclick = () => locked ? undefined : perform(async (acknowledge) => {
    const response = await fetch(`/api/walk/${page}/complete`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      // Practice 4's revise step is a browser checkpoint (app/practice.py), so completing sends them too.
      body: JSON.stringify({ code, ...hashes, ...(isPractice ? { events: practiceEvents() } : {}) })
    });
    const result = await response.json();
    if (!response.ok) throw Object.assign(new Error(result.error), { plain: Boolean(result.practice) });
    acknowledge();
    await load();
    show();
  });
  document.getElementById("walk-decisions").onclick = async (event) => answer(event.target.dataset.state);
  document.getElementById("walk-unfinished").onclick = async () => answer("unfinished");
  async function answer(state) {
    if (!state || !sources[current] || locked) return;
    return perform(async (acknowledge) => {
      const response = await fetch(`/api/walk/${page}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ code, source_id: sources[current].node_id, state, ...hashes })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      acknowledge();
      await load();
      show();
      document.getElementById("walk-message").textContent = "Review saved.";
    });
  }
  frame.addEventListener("load", async () => {
    try {
      frame.contentWindow.walkBusy = true;
      frame.contentWindow.guidedWalk = true;
      window.attachAnnotationAPI(frame.contentWindow, page, code);
      frame.contentWindow.onSavingChanged = setSaving;
      frame.contentWindow.onHelpKey = toggleHelp;
      await window.startSnapshotAnnotator(frame.contentWindow);
      frame.contentWindow.onAnnotationsChanged = async () => {
        await load();
        show();
      };
      await load(true);
      show();
    } catch (error) {
      document.getElementById("walk-position").textContent = error.message;
      document.getElementById("walk-complete").disabled = true;
    } finally {
      frame.contentWindow.walkBusy = false;
    }
  });
})();
