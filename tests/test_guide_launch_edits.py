"""The guide's launch-build edits (22 Dec 2026): it no longer describes the dark box the guided walk retired (Codex's
answer-buttons audit, section 5; annotator.js adds that box only outside the guided walk), it describes design D's
answer buttons as the tool shows them, and it suggests starting at the top of the page list, in the page list's own
words. Nothing else in the guide changes here; Kishan reviews other guide changes separately."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
GUIDE = (REPO / "app" / "guide" / "guide.txt").read_text(encoding="utf-8")
WALK = (REPO / "app" / "guided_walk.js").read_text(encoding="utf-8")
ANNOTATE = (REPO / "templates" / "annotate.html").read_text(encoding="utf-8")
INDEX = " ".join((REPO / "templates" / "index.html").read_text(encoding="utf-8").split())


def test_the_guide_no_longer_describes_the_retired_dark_box():
    assert "small dark box" not in GUIDE
    assert "if (!guided) document.body.appendChild(hud);" in (REPO / "app" / "annotator.js").read_text()


def test_the_guide_describes_design_d_as_the_tool_shows_it():
    assert ('2. The answer buttons "Targets reviewed", "None" and "Unsure", and below them "Unfinished", which takes '
            "back an element's answer.") in GUIDE
    assert "An answer that doesn't fit stays grey" in GUIDE
    assert 'click "Unfinished" below the answer buttons. Your saved parts stay.' in GUIDE
    assert "Take back this element's answer. Your saved parts stay." in ANNOTATE
    example = "2 elements still need an answer. Use the checklist to return to them."
    assert example in GUIDE
    assert "elements still need an answer. Use the checklist to return to them." in WALK


def test_the_guide_suggests_the_top_of_the_list_in_the_page_lists_words():
    sentence = "We suggest starting at the top of the list."
    assert f"\n{sentence}\n" in GUIDE and sentence in INDEX
