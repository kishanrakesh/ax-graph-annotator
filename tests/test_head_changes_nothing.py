"""A HEAD request changes nothing (Sol's audit of the launch fixes, 20 Dec 2026).

Flask answers HEAD on every GET route by running the GET handler and dropping the body. The optional review's GET
draws and saves a code's pairs, and a saved draw locks that code's first pass, so a bodyless HEAD locked a volunteer's
page before any pair was shown (audit targeted.log: "HEAD only: HTTP 200, 0 response bytes, 3 saved pairs,
locked=True, next edit HTTP 409"). The GET routes that write (the review's draw, the first-open time behind page
durations, the consent token) now refuse HEAD, and the sweep below fails if any GET route's HEAD changes a stored row.
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import annotation_store as store
import optional_review
import web_annotator as wa
from consent_helpers import issue
from test_prelaunch import participant
from test_guided_walk import walk, review, complete, write_page
from test_launch_review import trio, get_review


def draw(code):
    with store.transaction(wa.DATA_DIR) as db:
        return optional_review.saved_draw(db, "page1", code)


def stored_rows():
    """Every row of every table, so a sweep can tell whether anything was written."""
    db = sqlite3.connect(wa.DATA_DIR / "annotations.sqlite3")
    try:
        return list(db.iterdump())
    finally:
        db.close()


def test_head_on_the_optional_review_draws_nothing_and_leaves_the_first_pass_open(participant):
    viewer = participant
    trio(viewer)
    assert walk(viewer).json["review_available"] and draw(viewer.code) is None
    response = viewer.head(f"/api/optional-review/page1?code={viewer.code}")
    assert response.status_code == 405
    assert draw(viewer.code) is None
    assert not walk(viewer).json["first_pass_locked"]
    assert review(viewer, state="none").status_code == 200  # the next edit works
    assert complete(viewer).status_code == 200
    # The review itself still opens with GET, and then it locks as before.
    assert get_review(viewer).status_code == 200 and get_review(viewer).json["pairs"]
    assert walk(viewer).json["first_pass_locked"]


def test_head_on_every_get_route_changes_no_stored_row(participant):
    viewer = participant
    newcomer = wa.app.test_client()
    newcomer.code = issue(newcomer).json["code"]
    trio(viewer)  # page1: full, with the viewer's review open
    write_page(wa.DATA_DIR / "page2")  # page2: open, and never opened by anyone, so recruitment stays open too
    routes = [rule for rule in wa.app.url_map.iter_rules() if "GET" in rule.methods and rule.endpoint != "static"]
    assert {"api_optional_review", "api_get_walk", "view_snapshot", "consent"} <= {r.endpoint for r in routes}
    before = stored_rows()
    for rule in routes:
        for page in ("page1", "page2"):
            values = {"snapshot_id": page, "name": "example.png", "filename": "style.css"}
            url = wa.app.url_map.bind("localhost").build(rule.endpoint, {k: values[k] for k in rule.arguments})
            for c in (viewer, newcomer):
                response = c.head(url, query_string={"code": c.code})
                assert response.status_code in {200, 302, 403, 404, 405, 409}, (url, response.status_code)
                assert stored_rows() == before, f"HEAD {url} wrote a row"
    # GET still does what it did: the newcomer's first opening is recorded.
    assert newcomer.get(f"/api/walk/page2?code={newcomer.code}").status_code == 200
    assert stored_rows() != before
