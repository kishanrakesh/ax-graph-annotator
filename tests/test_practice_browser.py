"""The practice pages' result in the side panel, in a real browser (UI and practice jury, 20 Dec 2026; app/practice.py).

The server checks each page's saved work (tests/test_practice_checks.py); these tests check the side panel the
volunteer reads, and the checkpoints only the browser can keep: Practice 3's removal, and Practice 5's leaving with
"Back to List" and coming back. Chromium runs fully intercepted, as in tests/test_annotation_browser.py.
"""
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import practice
from test_annotation_browser import browser  # noqa: F401  (the module's Chromium)
from test_practice_pages import shipped  # noqa: F401


@pytest.fixture
def tab(browser, shipped):  # noqa: F811
    with browser.new_context(viewport={"width": 1366, "height": 900}) as context:
        context.add_init_script(f"localStorage.setItem('study_code', {json.dumps(shipped.code)})")

        def serve(route):
            request = route.request
            parsed = urlsplit(request.url)
            if parsed.netloc != "study.test":
                route.abort()
                return
            response = shipped.open(parsed.path + ("?" + parsed.query if parsed.query else ""),
                                    method=request.method, data=request.post_data,
                                    headers={"Content-Type": request.headers.get("content-type", "")})
            route.fulfill(status=response.status_code, body=response.data,
                          headers={k: v for k, v in response.headers.items()
                                   if k.lower() not in {"content-length", "transfer-encoding"}})
        context.route("**/*", serve)
        yield context.new_page()


def settled(tab, position, count):
    """Wait until the walk shows `position` with `count` saved parts and nothing is saving."""
    tab.wait_for_function("""([position, count]) => {
        const frame = document.getElementById('snapshot-frame').contentWindow;
        return document.getElementById('walk-position').textContent === position
            && document.getElementById('walk-state').textContent.endsWith(`; ${count} saved targets`)
            && frame && !frame.annotationBusy && !frame.walkBusy;
    }""", arg=[position, count])


def result(tab):
    """The side panel's result: each check's label, and the notes under them."""
    return ([(li.locator(".label").inner_text(), li.locator("span").nth(1).inner_text())
             for li in tab.locator("#practice-items li").all()],
            tab.locator("#practice-notes p").all_inner_texts())


def click_part(tab, words):
    """Click on the words themselves, as a person does: a click beside short text lands on its unnamed paragraph,
    which can't be a target. The pause keeps a second click on the same part from being a double click, which
    the annotator ignores (400 ms)."""
    tab.wait_for_timeout(450)
    element = tab.frames[1].get_by_text(words, exact=True)
    spot = element.evaluate("""el => {
        const range = document.createRange();
        range.selectNodeContents(el);
        const text = range.getBoundingClientRect(), box = el.getBoundingClientRect();
        return {x: text.left - box.left + text.width / 2, y: text.top - box.top + text.height / 2};
    }""")
    element.click(position=spot)


def test_practice_1_names_a_wrong_part_with_its_undo_then_confirms_the_right_one(tab):
    tab.goto("http://study.test/annotate/practice_1")
    settled(tab, "Source 1 of 1", 0)
    assert tab.locator("#practice-result").is_visible()
    assert result(tab) == ([("Not yet", 'The heading "Renew your books" is saved for "Renew".')], [])
    click_part(tab, "Town Library")
    settled(tab, "Source 1 of 1", 1)
    assert result(tab)[1] == [practice.WRONG_ONE_SOURCE.format(part="Town Library")]
    click_part(tab, "Town Library")
    settled(tab, "Source 1 of 1", 0)
    click_part(tab, "Renew your books")
    settled(tab, "Source 1 of 1", 1)
    assert result(tab) == ([("Done", 'The heading "Renew your books" is saved for "Renew".')], ["Practice 1 done."])


def test_practice_3_asks_its_question_only_after_the_undo_and_remembers_it(tab):
    tab.goto("http://study.test/annotate/practice_3")
    settled(tab, "Source 1 of 1", 0)
    click_part(tab, "Tea and coffee are in the back room.")
    settled(tab, "Source 1 of 1", 1)
    assert [label for label, _ in result(tab)[0]] == ["Done", "Not yet"]
    click_part(tab, "Tea and coffee are in the back room.")
    settled(tab, "Source 1 of 1", 0)
    labels, notes = result(tab)
    assert [label for label, _ in labels] == ["Done", "Done", "Not yet"] and notes == [practice.P3_QUESTION]
    click_part(tab, "Free bike repair evening")
    settled(tab, "Source 1 of 1", 1)
    assert result(tab)[1] == [practice.P3_HEADING, "Practice 3 done."]
    tab.reload()  # the checkpoints stay in this browser
    settled(tab, "Source 1 of 1", 1)
    assert result(tab)[1] == [practice.P3_HEADING, "Practice 3 done."]


def test_practice_4_refuses_two_unsure_answers_in_the_side_panel(tab):
    tab.goto("http://study.test/annotate/practice_4")
    settled(tab, "Source 1 of 2", 0)
    tab.locator('#walk-decisions [data-state="unsure"]').click()
    settled(tab, "Source 1 of 2", 0)
    tab.locator("#walk-next").click()
    settled(tab, "Source 2 of 2", 0)
    tab.locator('#walk-decisions [data-state="unsure"]').click()
    tab.wait_for_function("!document.getElementById('walk-complete').disabled")
    tab.locator("#walk-complete").click()
    tab.wait_for_function("t => document.getElementById('walk-message').textContent === t", arg=practice.NOT_READY)
    assert practice.P4_UNSURE.format(source="Sign up") in result(tab)[1]


def test_practice_5_confirms_the_return_after_back_to_list(tab):
    tab.goto("http://study.test/annotate/practice_5")
    settled(tab, "Source 1 of 2", 0)
    tab.locator("#walk-next").click()
    settled(tab, "Source 2 of 2", 0)
    click_part(tab, "Children under 12 swim with an adult.")
    settled(tab, "Source 2 of 2", 1)
    assert [label for label, _ in result(tab)[0]] == ["Done", "Not yet", "Not yet"]
    tab.locator("#back-to-list").click()
    tab.wait_for_url("http://study.test/")
    tab.goto("http://study.test/annotate/practice_5")
    settled(tab, "Source 2 of 2", 1)
    assert result(tab) == ([("Done", f'The sentence "{practice.POOL_SENTENCE}" is saved for "Pool rules".'),
                            ("Done", 'You left the page with "← Back to List".'),
                            ("Done", 'You opened Practice 5 again, and it came back to Source 2 of 2, "Pool rules", '
                                     'with the sentence still saved.')], ["Practice 5 done."])
