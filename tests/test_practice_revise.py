"""Practice 4 requires its go-back-and-revise step (Sol's audit of the launch fixes, 20 Dec 2026).

It reported Done when both parts were saved up front and each element answered once, skipping the step it exists to
teach (audit targeted.log). The browser now records two checkpoints: both elements answered ("answered_both"), then
"Sign up" changed after that ("revised", its answer back to unfinished). Completion needs both, and the side panel
names the step while it is missing, so a volunteer who saved everything up front can still finish.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import practice
import web_annotator as wa
from test_practice_checks import click, move, answer, done
from test_practice_pages import shipped
from test_practice_returns import Browser

FOUR = "practice_4"


def act(b, step, *args):
    """One volunteer action, then the refresh the side panel does after it (guided_walk.js)."""
    step(b.c, FOUR, *args)
    return b.check(FOUR)


def complete(b):
    hashes = b.load(FOUR)
    return b.c.post(f"/api/walk/{FOUR}/complete", json={
        "code": b.code, "graph_sha256": hashes["graph_sha256"], "snapshot_sha256": hashes["snapshot_sha256"],
        "events": sorted(b.events)})


def test_saving_both_parts_up_front_and_answering_once_is_not_done(shipped):
    b = Browser(shipped)
    b.load(FOUR, opened=True)
    act(b, click, "Sign up", practice.BREAD_HEADING)
    act(b, click, "Sign up", practice.BREAD_TIME)
    act(b, answer, "Sign up", "targets")
    act(b, move, "Print this page")
    check = act(b, answer, "Print this page", "none")
    assert not check["done"] and not check["can_complete"]
    assert check["notes"] == [practice.P4_REVISE]
    refused = complete(b)
    assert refused.status_code == 422 and refused.json["error"] == practice.NOT_READY
    assert not b.load(FOUR)["completed"]
    # The note's way through: back to "Sign up", the sentence removed and saved again, answered again.
    act(b, move, "Sign up")
    act(b, click, "Sign up", practice.BREAD_TIME)
    act(b, click, "Sign up", practice.BREAD_TIME)
    act(b, answer, "Sign up", "targets")
    assert complete(b).status_code == 200
    assert b.check(FOUR)["done"]


def test_the_taught_path_is_done(shipped):
    b = Browser(shipped)
    b.load(FOUR, opened=True)
    act(b, click, "Sign up", practice.BREAD_HEADING)
    act(b, answer, "Sign up", "targets")
    act(b, move, "Print this page")
    act(b, answer, "Print this page", "none")
    act(b, move, "Sign up")  # Previous
    reopened = act(b, click, "Sign up", practice.BREAD_TIME)
    assert reopened["notes"] == [practice.P4_REOPENED] and done(reopened) == [True, True, True, False, False]
    act(b, answer, "Sign up", "targets")
    assert complete(b).status_code == 200
    finished = b.check(FOUR)
    assert finished["done"] and finished["summary"] == "Practice 4 done."
    # Another browser with the same code (the video's private window) has no checkpoints; the page is still done.
    fresh = wa.app.test_client()
    fresh.code = b.code
    other = Browser(fresh)
    assert other.check(FOUR, opened=True)["done"]


def test_completion_without_the_browsers_checkpoints_is_refused(shipped):
    b = Browser(shipped)
    b.load(FOUR, opened=True)
    act(b, click, "Sign up", practice.BREAD_HEADING)
    act(b, answer, "Sign up", "targets")
    act(b, move, "Print this page")
    act(b, answer, "Print this page", "none")
    act(b, move, "Sign up")
    act(b, click, "Sign up", practice.BREAD_TIME)
    act(b, answer, "Sign up", "targets")
    b.events.clear()  # another browser, or storage cleared
    assert complete(b).status_code == 422
