"""Practice 5 judges the return that actually happened (Sol's audit of the launch fixes, 20 Dec 2026).

The check used to read the current saved position, so a page that reopened on Source 1 claimed it had come back to
Source 2 once the volunteer pressed Next (audit targeted.log), and pressing Previous after a correct return undid it.
It now judges the position the page restored when it opened again after "← Back to List". And Back to List pressed
while the checklist was still refreshing after the save recorded nothing; it now records the leave either way, and the
opening judges it.

Browser below keeps the checkpoints the way app/guided_walk.js does: it sends them with each walk request, adds what
the check records, drops what it forgets, and on Back to List adds the check's on_leave.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import practice
import web_annotator as wa
from test_practice_checks import click, move, source_id, done
from test_practice_pages import shipped

FIVE = "practice_5"


class Browser:
    def __init__(self, client):
        self.c, self.code, self.events, self.on_leave = client, client.code, set(), None

    def load(self, page, opened=False):
        """guided_walk.js load(): opened only when the page itself (re)loads."""
        query = {"code": self.code}
        if self.events:
            query["events"] = ",".join(sorted(self.events))
        if opened:
            query["opened"] = "1"
        body = self.c.get(f"/api/walk/{page}", query_string=query).json
        check = body["practice_check"]
        self.events |= set(check.get("record") or [])
        self.events -= set(check.get("forget") or [])
        self.on_leave = check.get("on_leave")
        return body

    def check(self, page, opened=False):
        return self.load(page, opened)["practice_check"]

    def back_to_list(self):
        if self.on_leave:
            self.events.add(self.on_leave)


def save_and_leave(b):
    b.load(FIVE, opened=True)
    move(b.c, FIVE, "Pool rules")
    b.load(FIVE)
    click(b.c, FIVE, "Pool rules", practice.POOL_SENTENCE)
    b.load(FIVE)
    b.back_to_list()


def test_a_correct_return_stays_done_when_the_volunteer_moves_on(shipped):
    b = Browser(shipped)
    save_and_leave(b)
    reopened = b.load(FIVE, opened=True)
    assert reopened["current_source"] == source_id(FIVE, "Pool rules")
    assert reopened["practice_check"]["done"]
    move(b.c, FIVE, "See today's hours")  # Previous, after the return
    after = b.check(FIVE)
    assert after["done"] and done(after) == [True, True, True]


def test_a_return_to_source_1_is_not_made_right_by_pressing_next(shipped):
    b = Browser(shipped)
    save_and_leave(b)
    move(b.c, FIVE, "See today's hours")  # another tab moves the saved position before the reopen
    reopened = b.load(FIVE, opened=True)
    assert reopened["current_source"] == source_id(FIVE, "See today's hours")
    assert not reopened["practice_check"]["done"]
    move(b.c, FIVE, "Pool rules")  # Next, in the page that reopened on Source 1
    after = b.check(FIVE)
    assert not after["done"] and done(after) == [True, False, False]
    # Leaving and coming back again, from Source 2, completes it.
    b.back_to_list()
    assert b.check(FIVE, opened=True)["done"]


def test_back_to_list_during_the_refresh_after_the_save_still_counts(shipped):
    b = Browser(shipped)
    b.load(FIVE, opened=True)
    move(b.c, FIVE, "Pool rules")
    b.load(FIVE)  # the last check the panel has before the save
    click(b.c, FIVE, "Pool rules", practice.POOL_SENTENCE)  # saved; the checklist hasn't refreshed yet
    b.back_to_list()
    assert b.check(FIVE, opened=True)["done"]


def test_leaving_before_saving_does_not_count_and_the_steps_still_work_after(shipped):
    b = Browser(shipped)
    b.load(FIVE, opened=True)
    b.back_to_list()  # left at once
    early = b.check(FIVE, opened=True)
    assert not early["done"] and done(early) == [False, False, False]
    save_and_leave(b)
    assert b.check(FIVE, opened=True)["done"]


def test_the_browser_marks_the_opening_and_records_a_leave_during_the_refresh():
    import subprocess
    import playwright
    node = Path(playwright.__file__).parent / "driver" / "node"
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run([str(node), str(repo / "tests/js/practice_leave.cjs"), str(repo)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "practice leave ok"
