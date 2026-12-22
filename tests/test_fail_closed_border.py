"""The green border fails closed (launch build, 22 Dec 2026). When the server resolves a click to a graph node whose
address matches nothing in the saved page, the tool used to draw the green border on the clicked element and save the
pair anyway, so a volunteer saw one element marked while another was saved. Now it saves nothing, draws no border and
shows the approved refusal, "This spot can't be saved. Try clicking directly on the part you mean." A click whose
node the page can show still saves, as before. Chromium runs fully intercepted, as in test_annotation_browser.py."""
import json

import pytest

from test_annotation_browser import browser, page, open_walk, wait_target_count  # noqa: F401
from test_guided_walk import client, TARGET  # noqa: F401
import click_resolution

REFUSAL = "⛔ " + click_resolution.REFUSE_NO_GRAPH_MATCH


def toasts(page):
    return page.evaluate("""() => [...document.getElementById('snapshot-frame').contentDocument.body.children]
        .map(el => el.textContent.trim()).filter(text => text.startsWith('⛔') || text.startsWith('✅'))""")


def green_borders(frame):
    return frame.locator("._annotHighlight").evaluate_all(
        "boxes => boxes.filter(box => box.style.borderColor === 'limegreen').length")


@pytest.mark.parametrize("address", ["/html[1]/body[1]/div[9]", "", "/html[1]/body[1]/p[1]/x-shadow[1]"])
def test_a_part_the_saved_page_cannot_show_is_refused_and_not_saved(page, client, address):  # noqa: F811
    frame = open_walk(page)
    page.route("**/api/resolve/page1", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"ok": True, "node_id": "target", "xpath": address, "role": "statictext", "name": "Label"})))
    frame.locator(f"xpath={TARGET}").click()
    page.wait_for_function("refusal => [...document.getElementById('snapshot-frame').contentDocument.body.children]"
                           ".some(el => el.textContent.trim() === refusal)", arg=REFUSAL)
    wait_target_count(page, 0)
    assert client.get(f"/api/annotations/page1?code={client.code}").json == [], "nothing saved"
    assert green_borders(frame) == 0, "no border"
    assert not [text for text in toasts(page) if text.startswith("✅")]


def test_a_part_the_saved_page_can_show_still_saves(page, client):  # noqa: F811
    frame = open_walk(page)
    frame.locator(f"xpath={TARGET}").click()
    wait_target_count(page, 1)
    assert len(client.get(f"/api/annotations/page1?code={client.code}").json) == 1
    assert green_borders(frame) == 1


def test_the_page_script_uses_the_approved_wording():
    from pathlib import Path
    script = (Path(__file__).resolve().parents[1] / "app" / "annotator.js").read_text()
    assert json.dumps(click_resolution.REFUSE_NO_GRAPH_MATCH) in script
