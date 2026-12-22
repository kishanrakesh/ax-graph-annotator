"""The page list starts with the tutorial (UI and practice jury, 20 Dec 2026): the guide, the video and the five
practice pages, with the approved live session, above the study pages. Nothing is blocked; the order is made obvious.

The tutorial's wording is reused, not new: the guide's own sentences (app/guide/guide.txt, approved by Kishan) and the
approved Procedures (Cayuse, 3 Nov: "a written guide, a short video and a few short practice pages ... Participants
who prefer can instead have a live session with a researcher on Microsoft Teams"). The video stays "to be added"
until he records it (web_annotator.TUTORIAL_VIDEO_URL).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import web_annotator as wa
from test_annotation_browser import browser  # noqa: F401
from test_practice_browser import tab  # noqa: F401
from test_practice_pages import shipped  # noqa: F401
from test_rehearsal_fixes import rendered_contrast
from test_walk_cap import write_walk_page

REPO = Path(__file__).resolve().parents[1]
GUIDE = " ".join((REPO / "app" / "guide" / "guide.txt").read_text(encoding="utf-8").split())
CONSENT = (REPO / "app" / "consent.txt").read_text(encoding="utf-8")
PRACTICE = ["Practice 1", "Practice 2", "Practice 3", "Practice 4", "Practice 5"]


def open_list(tab):
    write_walk_page(wa.DATA_DIR / "study_page", 3)
    tab.goto("http://study.test/")
    tab.locator("#snapshots .snapshot-card").first.wait_for()
    tab.locator("#practice-pages .snapshot-card").first.wait_for()


def titles(tab, grid):
    return tab.locator(f"{grid} .snapshot-card h3").all_inner_texts()


def top(tab, selector):
    return tab.locator(selector).first.bounding_box()["y"]


def test_the_page_list_opens_with_the_tutorial_above_the_study_pages(tab):  # noqa: F811
    open_list(tab)
    tutorial = tab.locator("#tutorial")
    assert tutorial.locator("h2").inner_text() == "Start here: the tutorial"
    steps = tutorial.locator("ol > li").all_inner_texts()
    assert steps == ["Volunteer guide: read it first.", "Video: to be added",
                     "Practice pages: each one teaches one thing, so do them in order."]
    assert tutorial.locator("ol > li").first.locator("a").get_attribute("href") == "/guide"
    # The practice pages sit in the tutorial, in order; the study pages follow, under their own heading.
    assert titles(tab, "#practice-pages") == PRACTICE
    assert titles(tab, "#snapshots") == ["Study Page"]
    assert top(tab, "#tutorial") < top(tab, "#study-pages") < top(tab, "#snapshots .snapshot-card")
    assert top(tab, "#practice-pages .snapshot-card") < top(tab, "#study-pages")
    # Readable on the gradient: the section is its own light panel.
    assert rendered_contrast(tab, "#tutorial-intro") >= 4.5
    assert rendered_contrast(tab, "#study-pages > p") >= 4.5


def test_the_public_tutorial_identifies_the_demo_and_public_contact(tab):
    open_list(tab)
    live = " ".join(tab.locator("#tutorial .live-session").inner_text().split())
    assert "This is a local development demo." in live
    assert "Kishan.Rakesh@UTDallas.edu" in live


def test_study_pages_stay_open_before_the_tutorial_is_done(tab):  # noqa: F811
    open_list(tab)
    tab.locator("#snapshots .snapshot-card a.btn-annotate").first.click()
    tab.wait_for_url("http://study.test/annotate/study_page")


def test_the_video_step_links_once_the_video_is_recorded(tab, monkeypatch, tmp_path):  # noqa: F811
    # The tool serves the video itself since 22 Dec 2026 (test_tutorial_video.py): the link shows once the file is in place.
    recorded = tmp_path / "tutorial.mp4"
    recorded.write_bytes(b"video")
    monkeypatch.setattr(wa, "TUTORIAL_VIDEO", recorded)
    open_list(tab)
    video = tab.locator("#tutorial-video")
    assert video.inner_text() == "Video: watch it after the guide."
    assert video.locator("a").get_attribute("href") == "/tutorial-video"
