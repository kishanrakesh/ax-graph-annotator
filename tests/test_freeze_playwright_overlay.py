"""Playwright's inspector overlay comes out of the frozen page (launch build, 22 Dec 2026). Every study capture, and six
of the eight pilots, end with an empty <x-pw-glass popover="manual" style="inset: 0px; ...; pointer-events: none;
display: flex; ..."> left by page.pause() during capture. It belongs to no website. The freeze drops every element
whose tag starts with x-pw-, with anything inside it, and counts the x-pw- elements it dropped, in both modes and in
freeze_report.json. Nothing else in the page changes."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))
from freeze_assets import freeze  # noqa: E402

GLASS = ('<x-pw-glass popover="manual" style="inset: 0px; width: 100%; height: 100%; pointer-events: none; '
         'display: flex; position: fixed; z-index: 2147483647;"></x-pw-glass>')
CAPTURE = ('<html><head><style>p { color: red }</style></head><body><p style="margin: 0">Kept</p>'
           '<x-pw-highlight><x-pw-tooltip>Inspector &amp; tip<b>bold</b><br></x-pw-tooltip>tail<!-- c --></x-pw-highlight>'
           '<div>After</div></body>' + GLASS + '</html>')


def page_with(tmp_path, html):
    page = tmp_path / "pilot"
    page.mkdir(parents=True)
    (page / "manifest.json").write_text(json.dumps({"url": "https://origin.test/"}))
    (page / "snapshot.html").write_text(html)
    return page


@pytest.mark.parametrize("tolerant", [False, True])
def test_every_x_pw_element_and_its_contents_leave_the_frozen_page(tmp_path, tolerant):
    page = page_with(tmp_path, CAPTURE)
    result = freeze(page, fetch=lambda url: pytest.fail(f"nothing to download: {url}"), tolerant=tolerant)
    assert result["playwright_removed"] == 3  # x-pw-highlight, x-pw-tooltip, x-pw-glass
    frozen = (page / "snapshot.html").read_text()
    for gone in ("x-pw", "Inspector", "bold", "tail", "<!-- c -->", "<br>"):
        assert gone not in frozen
    assert "<div>After</div></body>" in frozen and ">Kept</p>" in frozen
    css = "".join(p.read_text() for p in (page / "assets").glob("*.css"))
    assert "margin: 0" in css and "pointer-events" not in css, "the overlay's style is not frozen either"
    if tolerant:
        report = json.loads((page / "freeze_report.json").read_text())
        assert report["playwright_removed"] == 3


def test_a_page_without_the_overlay_reports_none_removed(tmp_path):
    page = page_with(tmp_path, "<html><body><p>Plain</p></body></html>")
    assert freeze(page, tolerant=True)["playwright_removed"] == 0
    assert json.loads((page / "freeze_report.json").read_text())["playwright_removed"] == 0
