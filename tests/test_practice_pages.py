"""The five practice pages ship in the branch (deploy candidate, 18 Dec 2026) and are reachable, one feature each, as
the approved Procedures describe ("a few short practice pages, each practising one part of the tool"). The walk cap
never applies to them.

The pages are frozen captures: their snapshot.html, page.graph.json, manifest.json and assets/ are committed under
data/ (force-added past .gitignore, like the deploy-only study captures). Their topics match the guide's Step 3.
On 20 Dec 2026 they were rebuilt without the yellow instruction box (the practice-page capture pipeline the same
pipeline as the 14 Dec captures): its sentences were graph nodes, so a volunteer could save them as targets (UI and
practice jury). The instructions now sit in the side panel (app/practice.py), word for word.
"""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from consent_helpers import issue
from test_walk_cap import write_walk_page
import guided_walk
import practice
import web_annotator as wa

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
FEATURES = {  # the guide's Step 3, and each page's own title
    "practice_1": "Practice 1: saving one part",
    "practice_2": "Practice 2: saving several parts",
    "practice_3": "Practice 3: removing a part",
    "practice_4": "Practice 4: saving your answers",
    "practice_5": "Practice 5: leaving and coming back",
}
WALKS = {"practice_1": 1, "practice_2": 1, "practice_3": 1, "practice_4": 2, "practice_5": 2}
WALK_NAMES = {  # the made-up sites themselves did not change when the instruction box left them
    "practice_1": [("button", "Renew")],
    "practice_2": [("button", "Count me in")],
    "practice_3": [("button", "Book a slot")],
    "practice_4": [("button", "Sign up"), ("link", "Print this page")],
    "practice_5": [("button", "See today's hours"), ("link", "Pool rules")],
}


@pytest.fixture
def shipped(tmp_path, monkeypatch):
    """The app serving a copy of the shipped practice pages (so no database lands in the repo), with a fresh code."""
    for page in FEATURES:
        shutil.copytree(DATA / page, tmp_path / "data" / page)
    monkeypatch.setattr(wa, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(wa, "APP_DIR", REPO / "app")
    monkeypatch.setattr(wa, "_GRAPH_INDEX_CACHE", {})
    monkeypatch.setattr(wa, "_SNAPSHOT_SHA_CACHE", {})
    c = wa.app.test_client()
    c.code = issue(c).get_json()["code"]
    return c


def test_the_five_practice_pages_ship_with_all_assets():
    for page in FEATURES:
        for name in ("snapshot.html", "page.graph.json", "manifest.json"):
            assert (DATA / page / name).is_file()
        for asset in (DATA / page / "assets").iterdir():
            assert asset.stem == hashlib.sha256(asset.read_bytes()).hexdigest()


def test_each_practice_page_is_listed_first_and_opens_with_its_own_short_walk(shipped):
    listed = shipped.get(f"/api/snapshots?code={shipped.code}").json
    assert [s["name"] for s in listed[:5]] == ["Practice 1", "Practice 2", "Practice 3", "Practice 4", "Practice 5"]
    for page, title in FEATURES.items():
        assert title in (DATA / page / "snapshot.html").read_text(encoding="utf-8")
        assert shipped.get(f"/annotate/{page}").status_code == 200
        assert shipped.get(f"/snapshot/{page}/view?code={shipped.code}").status_code == 200
        body = shipped.get(f"/api/walk/{page}?code={shipped.code}").json
        assert body["practice"] is True and body["total"] == WALKS[page]
        graph = json.loads((DATA / page / "page.graph.json").read_text(encoding="utf-8"))
        assert [s["node_id"] for s in body["sources"]] == [
            s["node_id"] for s in guided_walk.sources(graph, wa.widget_roles())]


def test_the_walk_cap_never_applies_to_a_practice_page(tmp_path, monkeypatch):
    write_walk_page(tmp_path / "practice_9", 60)   # a practice page far above the cap
    write_walk_page(tmp_path / "study_page", 60)
    monkeypatch.setattr(wa, "DATA_DIR", tmp_path)
    assert len(wa.walk_sources("practice_9")) == 60
    assert len(wa.walk_sources("study_page")) == guided_walk.WALK_CAP == 50


def instruction_units(page):
    """Every sentence of a practice page's instructions: its title, setup, task, steps and closing line."""
    text = practice.instructions(page)
    return [text["title"], text["setup"], text["task"], *text["steps"], *filter(None, [text.get("note")]),
            text["after"]]


def test_no_practice_instruction_text_is_a_node_of_any_practice_graph():
    markers = ("Setup:", "Task:", "of 5:", "Back to List", "top right")
    for page in FEATURES:
        graph = json.loads((DATA / page / "page.graph.json").read_text(encoding="utf-8"))
        names = [" ".join((node.get("text") or "").split()) for node in graph["nodes"]]
        for unit in instruction_units(page):
            assert not any(unit in name for name in names), f"{page}: instruction text is a node: {unit}"
        assert not [name for name in names if any(m in name for m in markers)], page
        # The captured page holds only the made-up site: no instruction box, no node outside the site's box.
        html = (DATA / page / "snapshot.html").read_text(encoding="utf-8")
        assert 'class="practice"' not in html and "Setup:" not in html and "Task:" not in html
        boxes = {node["xpath"].split("/")[4] for node in graph["nodes"]
                 if (node.get("xpath") or "").startswith("/html[1]/body[1]/main[1]/div[")}
        assert boxes == {"div[1]"}, f"{page}: {boxes}"
        walk = guided_walk.sources(graph, wa.widget_roles())
        assert [(s["role"], s["name"]) for s in walk] == WALK_NAMES[page]


def test_the_old_instruction_heading_can_no_longer_be_saved_as_a_target(shipped):
    """The jury's probe: on the 14 Dec page, the box's heading "Practice 1 of 5: saving one part" saved as a target."""
    graph = json.loads((DATA / "practice_1" / "page.graph.json").read_text(encoding="utf-8"))
    renew = next(s for s in guided_walk.sources(graph, wa.widget_roles()) if s["name"] == "Renew")
    response = shipped.post("/api/annotations/practice_1", json={
        "annotator": shipped.code, "source": renew["xpath"],
        "target": "/html[1]/body[1]/main[1]/div[1]/p[1]/strong[1]/#text[1]",
        "target_text": "Practice 1 of 5: saving one part"})
    assert response.status_code == 422, response.json
    assert shipped.get(f"/api/annotations/practice_1?code={shipped.code}").json == []


def test_each_practice_pages_instructions_are_in_the_side_panel_outside_the_page(shipped):
    from html import unescape
    for page in FEATURES:
        shell = shipped.get(f"/annotate/{page}").text
        assert '<section id="practice-panel"' in shell, f"{page}: no practice instructions in the side panel"
        start = shell.index('<section id="practice-panel"')
        panel = unescape(shell[start:shell.index("</section>", start)])
        assert start > shell.index('<aside id="walk-panel"')  # the side panel, not the page's frame
        for unit in instruction_units(page):
            assert unit in panel, f"{page}: missing from the side panel: {unit}"
    write_walk_page(wa.DATA_DIR / "study_page", 3)
    assert 'id="practice-panel"' not in shipped.get("/annotate/study_page").text
