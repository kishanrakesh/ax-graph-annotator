"""Readable page names (deploy candidate, 18 Dec 2026): the page list and the annotation screen's top bar name a
study page by its site and version, not by its folder name, and the page list's cards carry no developer text.

A study capture's folder is <sample>__<site>__<version> (scripts/main_capture_configs.py; app/screen.py
--site-variants), e.g. sample__example_test__seeded_login. The name comes from the folder name alone:
no new data field.
"""
import json
import re

import pytest

from test_annotation_browser import browser, page, client  # noqa: F401
from test_guided_walk import write_page
import web_annotator as wa

STUDY = {
    "sample__example_test__logged_out": "example.test (logged out)",
    "sample__other_test__seeded_login": "other.test (logged in)",
    "sample__third_test__seeded_search": "third.test (after a search)",
}


@pytest.mark.parametrize("folder, name", [
    *STUDY.items(),
    ("practice_1", "Practice 1"),
    ("practice_5", "Practice 5"),
    ("twitter_page", "Twitter Page"),                             # other folders read as before
    ("sample__example_test__other", "Sample  Example Test  Other"),
])
def test_page_name_reads_site_and_version_from_the_folder_name(folder, name):
    assert wa.page_name(folder) == name


def add_study_pages():
    for folder in STUDY:
        write_page(wa.DATA_DIR / folder)
        (wa.DATA_DIR / folder / "manifest.json").write_text(json.dumps({"url": "https://example.test/"}))


def test_the_page_list_and_the_top_bar_show_readable_names(page, client):  # noqa: F811
    add_study_pages()
    listed = {s["id"]: s["name"] for s in client.get(f"/api/snapshots?code={client.code}").json}
    assert {folder: listed[folder] for folder in STUDY} == STUDY

    page.goto("http://study.test/")
    page.locator(".snapshot-card").first.wait_for()
    cards = page.locator(".snapshot-card")
    titles = [cards.nth(i).locator("h3").inner_text() for i in range(cards.count())]
    assert set(STUDY.values()) <= set(titles)
    text = page.locator("#snapshots").inner_text()
    for folder in STUDY:
        assert folder not in text  # no folder names
    assert "ID:" not in text and "Graph ✓" not in text and "Invalid Date" not in text

    folder, name = next(iter(STUDY.items()))
    page.goto(f"http://study.test/annotate/{folder}")
    assert page.locator("#snapshot-name").inner_text() == name
    assert page.title() == f"Annotating: {name}"


# The page list's leftover developer text, removed as whole units on 19 Dec 2026 (Kishan's call 6, jury verdict
# 19 Dec): the heading, the tagline and two of the three count cards. The volunteer's own count stays.
DEVELOPER_TEXT = ("Accessibility Annotation Platform", "Crowdsource webpage accessibility relationships",
                  "Snapshots Available", "With Graphs")


def test_the_page_list_shows_no_developer_text(page, client):  # noqa: F811
    add_study_pages()
    page.goto("http://study.test/")
    page.locator(".snapshot-card").first.wait_for()
    page.locator(".stat-card").first.wait_for()  # the script that fills the count cards has run
    body = page.locator("body")
    shown, markup = body.inner_text(), body.inner_html()  # what a volunteer sees; the markup and scripts behind it
    assert [words for words in DEVELOPER_TEXT if words in shown or words in markup] == []
    assert [" ".join(card.split()) for card in page.locator(".stat-card").all_inner_texts()] == ["0 Your Annotations"]
