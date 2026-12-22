"""The optional review keeps its refusal on screen (deploy candidate, 18 Dec 2026).

The review page's show() runs on every resize and zoom, and on a ResizeObserver callback that can land after the
pairs request has failed. It used to write "No pairs are available." over the refusal, so a refused code sometimes saw
the wrong message (test_refused_optional_review_records_no_page_visit timed out in about 1 run in 8).
"""
import pytest

from consent_helpers import issue
from test_annotation_browser import browser, page, client  # noqa: F401
from test_launch_review import finish, trio, walk
import web_annotator as wa

REFUSED = "This review is available only to this page's three counted annotators."
NOT_YET = "The optional review opens after the page's other annotators finish."


def message(page):  # noqa: F811
    return page.evaluate("document.getElementById('review-message').textContent")


@pytest.mark.parametrize("finished, expected", [(3, REFUSED), (2, NOT_YET)])
def test_a_refusal_stays_on_screen_after_the_window_resizes(page, client, finished, expected):  # noqa: F811
    annotator = wa.app.test_client()
    annotator.code = issue(annotator).json["code"]
    if finished == 3:
        trio(annotator)  # three counted annotators; the browser's code is not one of them
    else:
        client.get(f"/api/walk/page1?code={client.code}")
        walk(annotator)
        finish(annotator)
        finish(client)  # two completions, the browser's code among them: the review is not open yet
    page.goto("http://study.test/optional-review/page1")
    page.wait_for_function("t => document.getElementById('review-message').textContent === t", arg=expected)
    for size in ({"width": 1000, "height": 700}, {"width": 1366, "height": 900}):
        page.set_viewport_size(size)
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        assert message(page) == expected
    page.select_option("#snapshot-zoom", "1.5")
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    assert message(page) == expected
