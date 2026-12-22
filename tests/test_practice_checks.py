"""Practice pages that check themselves (UI and practice jury, 20 Dec 2026; app/practice.py).

Each practice page's result is checked from the volunteer's own server-confirmed work: the right parts saved for the
right element, the removal done, the answers right, the return restored. A wrong part is named with how to remove it.
What the saved state can't show is a checkpoint the browser sends back: an untouched Practice 3 and an undone one save
the same state, and so do Practice 5 before leaving and after coming back. Practice 4 completes only when its steps
are done; two Unsure answers used to complete it.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import guided_walk
import practice
import web_annotator as wa
from consent_helpers import issue
from test_practice_pages import shipped, DATA

TEA = "Tea and coffee are in the back room."


def graph_names(page):
    graph = json.loads((DATA / page / "page.graph.json").read_text(encoding="utf-8"))
    return {node["text"]: node["xpath"] for node in graph["nodes"] if node.get("text") and node.get("xpath")}


def source_xpath(page, name):
    graph = json.loads((DATA / page / "page.graph.json").read_text(encoding="utf-8"))
    return next(s["xpath"] for s in guided_walk.sources(graph, wa.widget_roles()) if s["name"] == name)


def source_id(page, name):
    graph = json.loads((DATA / page / "page.graph.json").read_text(encoding="utf-8"))
    return next(s["node_id"] for s in guided_walk.sources(graph, wa.widget_roles()) if s["name"] == name)


def click(c, page, source, part):
    """A click on a part's words while `source` is asked about: saves it, or removes it if it is already saved."""
    target = graph_names(page)[part]
    payload = {"annotator": c.code, "source": source_xpath(page, source), "target": target,
               "target_text": part if "#text" in target else None}
    saved = c.get(f"/api/annotations/{page}?code={c.code}").json
    if any(a["graph_mapping"]["source_id"] == source_id(page, source) and a["target"] == target for a in saved):
        response = c.delete(f"/api/annotations/{page}", json=payload)
        assert response.status_code == 200, response.json
    else:
        response = c.post(f"/api/annotations/{page}", json=payload)
        assert response.status_code == 201, response.json


def walk(c, page, events=()):
    query = f"&events={','.join(events)}" if events else ""
    response = c.get(f"/api/walk/{page}?code={c.code}{query}")
    assert response.status_code == 200
    return response.json


def result(c, page, events=()):
    return walk(c, page, events)["practice_check"]


def post_walk(c, page, **body):
    hashes = walk(c, page)
    return c.post(f"/api/walk/{page}", json={"code": c.code, "graph_sha256": hashes["graph_sha256"],
                                             "snapshot_sha256": hashes["snapshot_sha256"], **body})


def answer(c, page, source, state):
    response = post_walk(c, page, source_id=source_id(page, source), state=state)
    assert response.status_code == 200, response.json


def move(c, page, source):
    assert post_walk(c, page, current_source=source_id(page, source)).status_code == 200


def complete(c, page, events=()):
    hashes = walk(c, page)
    return c.post(f"/api/walk/{page}/complete", json={"code": c.code, "graph_sha256": hashes["graph_sha256"],
                                                      "snapshot_sha256": hashes["snapshot_sha256"],
                                                      "events": list(events)})


def done(check):
    return [item["done"] for item in check["items"]]


def test_practice_1_and_2_need_the_exact_parts_and_name_a_wrong_one_with_its_undo(shipped):
    c = shipped
    untouched = result(c, "practice_1")
    assert done(untouched) == [False] and untouched["notes"] == [] and not untouched["done"]
    click(c, "practice_1", "Renew", "Town Library")  # the right count, the wrong part
    wrong = result(c, "practice_1")
    assert walk(c, "practice_1")["sources"][0]["target_count"] == 1
    assert not wrong["done"] and done(wrong) == [False]
    assert wrong["notes"] == ['You saved "Town Library", which this task doesn\'t ask for. '
                              'To remove it, click "Town Library" on the page again.']
    click(c, "practice_1", "Renew", "Renew your books")
    assert done(result(c, "practice_1")) == [True] and not result(c, "practice_1")["done"]  # the extra still counts
    click(c, "practice_1", "Renew", "Town Library")
    right = result(c, "practice_1")
    assert right["done"] and right["notes"] == [] and right["summary"] == "Practice 1 done."

    click(c, "practice_2", "Count me in", "Spring plant swap")
    half = result(c, "practice_2")
    assert done(half) == [True, False] and not half["done"]
    click(c, "practice_2", "Count me in", "Saturday, 10 am to noon, by the garden gate.")
    assert result(c, "practice_2")["done"]


def test_practice_3_tells_an_undo_from_an_untouched_page_by_the_browsers_checkpoints(shipped):
    c = shipped
    other = wa.app.test_client()
    other.code = issue(other).json["code"]  # never touches the page
    assert result(other, "practice_3")["record"] == []
    click(c, "practice_3", "Book a slot", TEA)
    saved = result(c, "practice_3")
    assert saved["record"] == ["tea_saved"] and done(saved) == [True, False]
    click(c, "practice_3", "Book a slot", TEA)
    # The server's state is now the same as on a page never touched ...
    strip = lambda body: {k: v for k, v in body.items() if k != "practice_check"}
    assert strip(walk(c, "practice_3")) == strip(walk(other, "practice_3"))
    assert c.get(f"/api/annotations/practice_3?code={c.code}").json == []
    # ... so only the checkpoint the browser kept tells them apart.
    assert done(result(other, "practice_3")) == [False, False] and not result(other, "practice_3")["done"]
    undone = result(c, "practice_3", ["tea_saved"])
    assert done(undone) == [True, True, False] and undone["record"] == ["undo_done"]
    assert undone["notes"] == [practice.P3_QUESTION] and not undone["done"]


def test_practice_3_asks_for_a_choice_after_the_undo_and_then_gives_the_headings_reason(shipped):
    events = ["tea_saved", "undo_done"]
    c = shipped
    click(c, "practice_3", "Book a slot", TEA)  # chosen after the undo: it doesn't help
    tea = result(c, "practice_3", events)
    assert not tea["done"] and tea["notes"] == [practice.P3_TEA_AGAIN]
    click(c, "practice_3", "Book a slot", TEA)
    click(c, "practice_3", "Book a slot", "Every Tuesday from 6 pm to 8 pm.")
    other = result(c, "practice_3", events)
    assert other["done"] and other["notes"] == [
        'You chose "Every Tuesday from 6 pm to 8 pm." One part that helps is the heading '
        '"Free bike repair evening": it says what the slot is for.']
    click(c, "practice_3", "Book a slot", "Every Tuesday from 6 pm to 8 pm.")
    click(c, "practice_3", "Book a slot", "Free bike repair evening")
    heading = result(c, "practice_3", events)
    assert heading["done"] and heading["notes"] == [practice.P3_HEADING] and heading["summary"] == "Practice 3 done."
    # Before the undo, the same heading is a part this step doesn't ask for.
    fresh = wa.app.test_client()
    fresh.code = issue(fresh).json["code"]
    click(fresh, "practice_3", "Book a slot", "Free bike repair evening")
    early = result(fresh, "practice_3")
    assert not early["done"] and "Free bike repair evening" in early["notes"][0]


def test_two_unsure_answers_no_longer_complete_practice_4(shipped):
    c = shipped
    answer(c, "practice_4", "Sign up", "unsure")
    answer(c, "practice_4", "Print this page", "unsure")
    refused = complete(c, "practice_4")
    assert refused.status_code == 422
    assert refused.json == {"error": practice.NOT_READY, "practice": True}
    check = result(c, "practice_4")
    assert not check["done"] and not walk(c, "practice_4")["completed"]
    assert check["notes"] == [practice.P4_UNSURE.format(source="Sign up"),
                              practice.P4_UNSURE.format(source="Print this page")]
    # The other practice pages still complete as any page does.
    answer(c, "practice_1", "Renew", "none")
    assert complete(c, "practice_1").status_code == 200


def test_practice_4_goes_back_with_previous_and_answers_again_before_it_completes(shipped):
    c = shipped
    click(c, "practice_4", "Sign up", "Bread baking for beginners")
    answer(c, "practice_4", "Sign up", "targets")
    move(c, "practice_4", "Print this page")
    answer(c, "practice_4", "Print this page", "none")
    skipped = complete(c, "practice_4")  # without the revise step
    assert skipped.status_code == 422 and skipped.json["error"] == practice.NOT_READY
    move(c, "practice_4", "Sign up")
    click(c, "practice_4", "Sign up", "Four Thursday evenings, 6 pm to 8 pm.")
    # The browser kept "answered_both" when both were answered; this check records the revise (test_practice_revise.py).
    reopened = result(c, "practice_4", ["answered_both"])
    assert reopened["record"] == ["revised"]
    assert walk(c, "practice_4")["sources"][0]["state"] == "unfinished"
    assert reopened["notes"] == [practice.P4_REOPENED] and done(reopened) == [True, True, True, False, False]
    answer(c, "practice_4", "Sign up", "targets")
    events = ["answered_both", "revised"]
    assert result(c, "practice_4", events)["notes"] == []
    assert complete(c, "practice_4", events).status_code == 200
    finished = result(c, "practice_4", events)
    assert finished["done"] and finished["summary"] == "Practice 4 done." and walk(c, "practice_4")["completed"]
    # A part saved for the link is named, with how to reach it to remove it, and blocks completing again.
    move(c, "practice_4", "Print this page")
    click(c, "practice_4", "Print this page", "All flour and tools are provided.")
    stray = result(c, "practice_4")
    assert stray["notes"][0] == ('You saved "All flour and tools are provided." for "Print this page", which this task '
                                 'doesn\'t ask for. To remove it, go to "Print this page" and click '
                                 '"All flour and tools are provided." again.')


def test_practice_5_confirms_the_return_only_after_leaving_with_the_sentence_saved(shipped):
    # Back to List always records the leave (Sol's audit, 20 Dec 2026); the next opening judges it.
    # tests/test_practice_returns.py covers the judging itself.
    c = shipped
    assert result(c, "practice_5")["on_leave"] == "left_page"
    early = c.get(f"/api/walk/practice_5?code={c.code}&events=left_page&opened=1").json["practice_check"]
    assert early["forget"] == ["left_page"] and early["record"] == [] and not early["done"]  # left before saving
    click(c, "practice_5", "See today's hours", "Children under 12 swim with an adult.")  # Next was skipped
    wrong = result(c, "practice_5")
    assert '"See today\'s hours"' in wrong["notes"][0]
    click(c, "practice_5", "See today's hours", "Children under 12 swim with an adult.")
    move(c, "practice_5", "Pool rules")
    click(c, "practice_5", "Pool rules", "Children under 12 swim with an adult.")
    ready = result(c, "practice_5")
    assert done(ready) == [True, False, False]
    # Back to List records the checkpoint; a new client with the same code opens the page again.
    back = wa.app.test_client()
    back.code = c.code
    returned = back.get(f"/api/walk/practice_5?code={c.code}&events=left_page&opened=1").json
    assert returned["current_source"] == source_id("practice_5", "Pool rules")
    check = returned["practice_check"]
    assert check["record"] == ["came_back"] and check["forget"] == ["left_page"]
    assert check["done"] and check["summary"] == "Practice 5 done."
    # Without the checkpoint (another browser), the return can't be told from never leaving.
    assert done(result(back, "practice_5")) == [True, False, False]


def test_checkpoints_are_filtered_and_study_pages_have_no_practice_check(shipped):
    c = shipped
    assert result(c, "practice_1", ["bogus", "tea_saved"])["record"] == []
    assert not result(c, "practice_3", ["bogus"])["done"]
    from test_walk_cap import write_walk_page
    write_walk_page(wa.DATA_DIR / "study_page", 3)
    assert walk(c, "study_page", ["tea_saved"])["practice_check"] is None
    assert practice.check("study_page", [], {}, False) is None
