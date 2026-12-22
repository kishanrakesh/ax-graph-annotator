"""Practice 4's revise step and Practice 5's return, in a real browser (Sol's audit of the launch fixes, 20 Dec 2026).

The server side is in tests/test_practice_revise.py and tests/test_practice_returns.py; these drive the side panel
the volunteer uses, with the checkpoints the browser keeps and sends back (app/guided_walk.js).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import practice
from test_annotation_browser import browser  # noqa: F401
from test_practice_pages import shipped  # noqa: F401
from test_practice_browser import tab, settled, result, click_part  # noqa: F401


def answer(tab, state, position, count):
    tab.locator(f'#walk-decisions [data-state="{state}"]').click()
    tab.wait_for_function("() => document.getElementById('walk-message').textContent === 'Review saved.'")
    settled(tab, position, count)


def labels(tab):
    return [label for label, _ in result(tab)[0]]


def test_practice_4_taught_path_completes(tab):
    tab.goto("http://study.test/annotate/practice_4")
    settled(tab, "Source 1 of 2", 0)
    click_part(tab, practice.BREAD_HEADING)
    settled(tab, "Source 1 of 2", 1)
    answer(tab, "targets", "Source 1 of 2", 1)
    tab.locator("#walk-next").click()
    settled(tab, "Source 2 of 2", 0)
    answer(tab, "none", "Source 2 of 2", 0)
    tab.locator("#walk-previous").click()
    settled(tab, "Source 1 of 2", 1)
    click_part(tab, practice.BREAD_TIME)
    settled(tab, "Source 1 of 2", 2)
    assert result(tab)[1] == [practice.P4_REOPENED]
    answer(tab, "targets", "Source 1 of 2", 2)
    tab.locator("#walk-complete").click()
    tab.wait_for_function("() => document.getElementById('walk-message').textContent.startsWith('Page completed')")
    assert labels(tab) == ["Done"] * 5 and result(tab)[1] == ["Practice 4 done."]


def test_practice_4_up_front_saving_names_the_revise_step_and_then_completes(tab):
    tab.goto("http://study.test/annotate/practice_4")
    settled(tab, "Source 1 of 2", 0)
    click_part(tab, practice.BREAD_HEADING)
    settled(tab, "Source 1 of 2", 1)
    click_part(tab, practice.BREAD_TIME)
    settled(tab, "Source 1 of 2", 2)
    answer(tab, "targets", "Source 1 of 2", 2)
    tab.locator("#walk-next").click()
    settled(tab, "Source 2 of 2", 0)
    answer(tab, "none", "Source 2 of 2", 0)
    assert labels(tab) == ["Done", "Done", "Not yet", "Done", "Not yet"]
    assert result(tab)[1] == [practice.P4_REVISE]
    tab.locator("#walk-complete").click()
    tab.wait_for_function("t => document.getElementById('walk-message').textContent === t", arg=practice.NOT_READY)
    # The note's way through.
    tab.locator("#walk-previous").click()
    settled(tab, "Source 1 of 2", 2)
    click_part(tab, practice.BREAD_TIME)
    settled(tab, "Source 1 of 2", 1)
    click_part(tab, practice.BREAD_TIME)
    settled(tab, "Source 1 of 2", 2)
    answer(tab, "targets", "Source 1 of 2", 2)
    tab.locator("#walk-complete").click()
    tab.wait_for_function("() => document.getElementById('walk-message').textContent.startsWith('Page completed')")
    assert result(tab)[1] == ["Practice 4 done."]


def test_practice_5_stays_done_after_previous_and_a_leave_during_the_refresh_counts(tab):
    tab.goto("http://study.test/annotate/practice_5")
    settled(tab, "Source 1 of 2", 0)
    tab.locator("#walk-next").click()
    settled(tab, "Source 2 of 2", 0)
    click_part(tab, practice.POOL_SENTENCE)
    tab.locator("#back-to-list").click()  # at once, while the save's refresh may still be running
    tab.wait_for_url("http://study.test/")
    tab.goto("http://study.test/annotate/practice_5")
    settled(tab, "Source 2 of 2", 1)
    assert labels(tab) == ["Done", "Done", "Done"] and result(tab)[1] == ["Practice 5 done."]
    tab.locator("#walk-previous").click()
    settled(tab, "Source 1 of 2", 0)
    assert labels(tab) == ["Done", "Done", "Done"] and result(tab)[1] == ["Practice 5 done."]
