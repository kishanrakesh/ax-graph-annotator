"""The five practice pages' instructions, shown in the tool's side panel, and the check of each page's result.

Until 20 Dec 2026 the instructions were a yellow box inside each captured practice page, so their sentences were
nodes of the page graph and a volunteer could save them as targets (UI and practice jury, 20 Dec). They now sit in
the side panel, outside the page, word for word as they were in the box (data/practice_N/snapshot.html at fdacdcb).
The pages were rebuilt without the box by the pipeline that made them (the practice-page capture pipeline).

Practice 3 then asks for one choice of the volunteer's own, and Practice 4 gains a go-back-and-revise step and a
sentence on Unsure (the jury's verdict, built 20 Dec). Every page checks its result (check()): the parts saved, the
answers and the completion, from the volunteer's own server-confirmed work. What the saved state can't show (Practice
3's sentence saved and then removed, Practice 5's leaving and coming back) is a checkpoint the browser keeps and sends
back (EVENTS); the server stores none of it. Practice 4 completes only when its steps are done.
"""

INSTRUCTIONS = {
    "practice_1": {
        "title": "Practice 1 of 5: saving one part",
        "setup": "Setup: This is a made-up library page. It has one button, \"Renew\", and the tool has put a blue "
                 "border around it. The side panel on the right shows \"Source 1 of 1\".",
        "task": "Task: Click the heading \"Renew your books\" once.",
        "steps": [],
        "after": "When you are done, \"← Back to List\" at the top right of the screen takes you back to the page list.",
    },
    "practice_2": {
        "title": "Practice 2 of 5: saving several parts",
        "setup": "Setup: This is a made-up garden page. It has one button, \"Count me in\", with a blue border. One "
                 "button can have several saved parts. Each click saves one more part, and no special key is needed.",
        "task": "Task: Click the heading \"Spring plant swap\", wait for the pop-up, and then click the sentence "
                "\"Saturday, 10 am to noon, by the garden gate.\"",
        "steps": [],
        "after": "When you are done, \"← Back to List\" at the top right of the screen takes you back to the page list.",
    },
    "practice_3": {
        "title": "Practice 3 of 5: removing a part",
        "setup": "Setup: This is a made-up bike repair page. It has one button, \"Book a slot\", with a blue border. "
                 "Clicking a saved part a second time removes it, so a click by mistake is easy to undo.",
        "task": "Task: Click the sentence \"Tea and coffee are in the back room.\" once, wait for the pop-up that "
                "starts with ✅, and then click the same sentence again.",
        "steps": [],
        "after": "When you are done, \"← Back to List\" at the top right of the screen takes you back to the page list.",
    },
    "practice_4": {
        "title": "Practice 4 of 5: saving your answers",
        "setup": "Setup: This page has a button, \"Sign up\", and a link, \"Print this page\". The tool asks about them "
                 "in turn, starting with the button. Each answer button in the side panel saves at once, and "
                 "\"Complete page\" stays grey until both have an answer.",
        "task": "Task: Finish the page.",
        "steps": [
            "Click the heading \"Bread baking for beginners\", then click \"Targets reviewed\".",
            "Click \"Next\", then click \"None\".",
            # New, 20 Dec 2026: going back to revise an answer.
            "Click \"Previous\", then click the sentence \"Four Thursday evenings, 6 pm to 8 pm.\" Because you added "
            "a part after answering, \"Sign up\" goes back to \"unfinished\". Click \"Targets reviewed\" again.",
            "Click \"Complete page\".",
        ],
        # New, 20 Dec 2026: what Unsure is for.
        "note": "Choose \"Unsure\" only if you can't decide whether anything helps. You won't need it here.",
        "after": "\"← Back to List\" at the top right leads back to the page list.",
    },
    "practice_5": {
        "title": "Practice 5 of 5: leaving and coming back",
        "setup": "Setup: This page has a button, \"See today's hours\", and a link, \"Pool rules\". When you leave a "
                 "page, your saved parts stay saved, and the tool remembers which part of the page it was asking about.",
        "task": "Task: Leave this page in the middle and come back to it.",
        "steps": [
            "Click \"Next\".",
            "Click the sentence \"Children under 12 swim with an adult.\"",
            "Click \"← Back to List\" at the top right.",
            "In the page list, open \"Practice 5\" again.",
        ],
        "after": "This is the last practice page.",
    },
}


def instructions(snapshot_id):
    """The practice page's instructions for the side panel, or None for any other page."""
    return INSTRUCTIONS.get(snapshot_id)


# ---------------------------------------------------------------------
# Checking each practice page's result (20 Dec 2026). Every sentence below is new text for Kishan's review.
# ---------------------------------------------------------------------

# Browser checkpoints for what the saved state can't show. The client keeps them (localStorage, by code and page) and
# sends them back with each walk request; anything else it sends is ignored.
EVENTS = {"tea_saved", "undo_done", "left_page", "came_back", "answered_both", "revised"}

DONE_SUMMARY = "Practice {n} done."
NOT_READY = "Not yet: the side panel shows what is left to do in Practice 4."
WRONG_ONE_SOURCE = "You saved \"{part}\", which this task doesn't ask for. To remove it, click \"{part}\" on the page again."
WRONG_TWO_SOURCES = ("You saved \"{part}\" for \"{source}\", which this task doesn't ask for. "
                     "To remove it, go to \"{source}\" and click \"{part}\" again.")

TEA, BIKE_HEADING = "Tea and coffee are in the back room.", "Free bike repair evening"
P3_QUESTION = "Now you choose: which part of the page helps you understand \"Book a slot\"? Click it."
P3_HEADING = ("You chose the heading \"Free bike repair evening\". It helps because it says what the slot is for: "
              "a free bike repair evening.")
P3_OTHER = "You chose \"{part}\". One part that helps is the heading \"Free bike repair evening\": it says what the slot is for."
P3_TEA_AGAIN = "The tea sentence says nothing about \"Book a slot\". Click it again to remove it, then choose another part."

BREAD_HEADING, BREAD_TIME = "Bread baking for beginners", "Four Thursday evenings, 6 pm to 8 pm."
P4_REOPENED = "Adding a part sent \"Sign up\" back to unfinished. Click \"Targets reviewed\" again."
# New, 20 Dec 2026 (Sol's audit): shown when both parts were saved before answering, so the revise step was skipped.
P4_REVISE = ("This page also asks you to change \"Sign up\" after answering both. Go back to \"Sign up\" and click "
             "\"Four Thursday evenings, 6 pm to 8 pm.\" twice: once to remove it, once to save it again. Then click "
             "\"Targets reviewed\".")
P4_UNSURE = "\"{source}\" is answered Unsure. On this page you can tell what helps, so follow the steps instead."

POOL_SENTENCE = "Children under 12 swim with an adult."


def _item(text, done):
    return {"text": text, "done": bool(done)}


def _wrong(saved, allowed):
    """A note for each saved part the task doesn't ask for, saying how to remove it."""
    template = WRONG_ONE_SOURCE if len(allowed) == 1 else WRONG_TWO_SOURCES
    return [template.format(part=part, source=source)
            for source, parts in saved.items() for part in parts if part not in allowed.get(source, ())]


def _practice_1(saved, **_):
    parts = saved.get("Renew", [])
    return ([_item("The heading \"Renew your books\" is saved for \"Renew\".", "Renew your books" in parts)],
            _wrong(saved, {"Renew": {"Renew your books"}}), [], {})


def _practice_2(saved, **_):
    parts = saved.get("Count me in", [])
    want = ["Spring plant swap", "Saturday, 10 am to noon, by the garden gate."]
    return ([_item("The heading \"Spring plant swap\" is saved for \"Count me in\".", want[0] in parts),
             _item("The sentence \"Saturday, 10 am to noon, by the garden gate.\" is saved for \"Count me in\".",
                   want[1] in parts)],
            _wrong(saved, {"Count me in": set(want)}), [], {})


def _practice_3(saved, events, **_):
    """First the undo (the saved state alone can't tell an untouched page from an undone one, hence the two
    checkpoints), then one choice of the volunteer's own, answered with the reason the heading helps."""
    parts = saved.get("Book a slot", [])
    record = []
    tea_seen = "tea_saved" in events or TEA in parts
    if TEA in parts and "tea_saved" not in events:
        record.append("tea_saved")
    undone = "undo_done" in events or (tea_seen and not parts)
    if undone and "undo_done" not in events:
        record.append("undo_done")
    items = [_item(f"You saved the sentence \"{TEA}\"", tea_seen),
             _item("You removed it: its green border is gone and the count is back to 0.", undone)]
    if not undone:
        return items, _wrong(saved, {"Book a slot": {TEA}}), [], {"record": record}
    chosen = [part for part in parts if part != TEA]
    items.append(_item("You chose a part that helps you understand \"Book a slot\".", chosen))
    blocking, notes = [], []
    if TEA in parts:
        blocking.append(P3_TEA_AGAIN)
    elif not chosen:
        notes.append(P3_QUESTION)
    if chosen:
        # A chosen sentence ends with its own full stop: 'You chose "Every Tuesday from 6 pm to 8 pm." One ...'.
        notes.append(P3_HEADING if BIKE_HEADING in chosen
                     else P3_OTHER.format(part=chosen[0]).replace('.".', '."'))
    return items, blocking, notes, {"record": record}


def _practice_4(saved, states, completed, events, **_):
    """The revise step is two checkpoints: both elements answered ("answered_both"), then "Sign up" back to
    unfinished after that ("revised": a part added or removed, or Unfinished chosen). The saved state alone passed
    a volunteer who saved both parts up front and answered once (Sol's audit, 20 Dec 2026)."""
    parts = saved.get("Sign up", [])
    record = []
    answered_both = "answered_both" in events
    if not answered_both and states.get("Sign up") == "targets" and states.get("Print this page") == "none":
        answered_both = True
        record.append("answered_both")
    # A completed page passed this check when it completed, so another browser (no checkpoints) still shows it done.
    revised = "revised" in events or bool(completed)
    if answered_both and not revised and states.get("Sign up") == "unfinished":
        revised = True
        record.append("revised")
    items = [_item(f"The heading \"{BREAD_HEADING}\" is saved for \"Sign up\".", BREAD_HEADING in parts),
             _item("\"Print this page\" is answered None.", states.get("Print this page") == "none"),
             _item(f"You went back and saved the sentence \"{BREAD_TIME}\" for \"Sign up\" too.",
                   BREAD_TIME in parts and revised),
             _item("\"Sign up\" is answered Targets reviewed.", states.get("Sign up") == "targets"),
             _item("The page is complete.", completed)]
    blocking = _wrong(saved, {"Sign up": {BREAD_HEADING, BREAD_TIME}, "Print this page": set()})
    blocking += [P4_UNSURE.format(source=source) for source in ("Sign up", "Print this page")
                 if states.get(source) == "unsure"]
    notes = []
    if (BREAD_HEADING in parts and BREAD_TIME in parts and states.get("Sign up") == "unfinished"
            and states.get("Print this page") == "none"):
        notes.append(P4_REOPENED)
    elif answered_both and not revised and BREAD_TIME in parts:
        notes.append(P4_REVISE)
    ready = all(item["done"] for item in items[:4]) and not blocking
    return items, blocking, notes, {"can_complete": ready, "teaches_completion": True, "record": record}


def _practice_5(saved, states, current, events, opened, **_):
    """Back to List always records "left_page" (on_leave), even while the checklist is still refreshing after the
    save. The next opening of the page judges that leave from the position it restored: "came_back" if it came back
    to "Pool rules" with the sentence saved. Either way the leave is used up (forget), so a later Next or Previous
    can't change the verdict, and a failed return needs a new leave (Sol's audit, 20 Dec 2026: the check used the
    current position, so Next after reopening on Source 1 claimed the page had come back to Source 2)."""
    kept = POOL_SENTENCE in saved.get("Pool rules", [])
    left, came_back = "left_page" in events, "came_back" in events
    record, forget = [], []
    if opened and left:
        forget.append("left_page")
        left = False
        if kept and current == "Pool rules" and not came_back:
            came_back = True
            record.append("came_back")
    items = [_item(f"The sentence \"{POOL_SENTENCE}\" is saved for \"Pool rules\".", kept),
             _item("You left the page with \"← Back to List\".", left or came_back),
             _item("You opened Practice 5 again, and it came back to Source 2 of 2, \"Pool rules\", with the sentence "
                   "still saved.", came_back and kept)]
    blocking = _wrong(saved, {"Pool rules": {POOL_SENTENCE}, "See today's hours": set()})
    return items, blocking, [], {"record": record, "forget": forget, "on_leave": "left_page"}


CHECKS = {"practice_1": _practice_1, "practice_2": _practice_2, "practice_3": _practice_3,
          "practice_4": _practice_4, "practice_5": _practice_5}


def check(snapshot_id, sources, saved, completed, events=(), opened=False):
    """The practice page's result as the side panel shows it, or None for any other page.

    sources: the walk in page order, each with "name", "state" and "current" (the source being asked about);
    saved: source name -> the names of the parts saved for it, in saved order (the volunteer's own, current pairs);
    completed: the page's completion; events: the browser's checkpoints (filtered against EVENTS here);
    opened: the request is the page's own (re)load, not a refresh after a change."""
    fn = CHECKS.get(snapshot_id)
    if fn is None:
        return None
    states = {source["name"]: source["state"] for source in sources}
    current = next((source["name"] for source in sources if source.get("current")), None)
    items, blocking, notes, extra = fn(saved=saved, states=states, current=current, completed=completed,
                                       events=set(events) & EVENTS, opened=opened)
    done = all(item["done"] for item in items) and not blocking
    return {"items": items, "notes": blocking + notes, "done": done,
            "summary": DONE_SUMMARY.format(n=snapshot_id.rsplit("_", 1)[1]) if done else None,
            "record": extra.get("record", []), "forget": extra.get("forget", []), "on_leave": extra.get("on_leave"),
            "can_complete": extra.get("can_complete", True),
            "teaches_completion": extra.get("teaches_completion", False)}
