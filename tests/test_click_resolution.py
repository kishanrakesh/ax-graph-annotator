from consent_helpers import issue
"""
Click-resolution regression tests (Stage 2 tool repair, 2026-10-20).

The bug: a Shift-click on a label inside a list item saved the unnamed list item, because the tool only
ever sent the clicked ELEMENT's XPath and climbed to the nearest graph node. Reproduced on a fresh
Wikipedia capture: "Debra O'Connell" and "Radio:" both saved as role=listitem, name=''.
These tests pin the rules in app/click_resolution.py and the save endpoint that enforces them.

Run:  .venv/bin/python -m pytest tests/test_click_resolution.py -q
"""

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))

import click_resolution as cr  # noqa: E402

LI = "/html[1]/body[1]/ul[1]/li[1]"
A = "/html[1]/body[1]/ul[1]/li[2]/a[1]"
ROLES = {"none": 0, "listitem": 1, "statictext": 2, "link": 3, "generic": 4, "image": 5,
         "combobox": 6, "heading": 7}
NODES = [
    # (id, role, name, xpath)
    ("li", "listitem", "", LI),
    ("li_text", "statictext", "Debra O'Connell", LI + "/#text[1]"),
    ("bold_li", "listitem", "", "/html[1]/body[1]/ul[1]/li[3]"),  # its <b>Radio:</b> text is NOT in the graph
    ("h2", "heading", "Founders", "/html[1]/body[1]/h2[1]"),       # text collapsed into the heading
    ("link", "link", "Dana Walden", A),
    ("link_text", "statictext", "Dana Walden", A + "/#text[1]"),
    ("wrap", "generic", "", "/html[1]/body[1]/a[2]/div[1]"),     # icon wrapper inside a link
    ("icon_link", "link", "Cart", "/html[1]/body[1]/a[2]"),
    ("img", "image", "Company logo", "/html[1]/body[1]/img[1]"),
    ("cbox", "combobox", "", "/html[1]/body[1]/select[1]"),      # an unnamed control: the study's main case
    ("box", "generic", "", "/html[1]/body[1]/div[1]"),
]
WIDGETS = frozenset({"link", "button", "textbox", "searchbox", "combobox", "listbox",
                     "checkbox", "radio", "switch", "slider", "spinbutton"})


def _write_graph(path: Path):
    # Every node visible with a size, so the page's widgets form its guided walk: since 18 Dec the save
    # endpoint accepts a pair only for a walk source (tests/test_walk_cap_paths.py). Resolution ignores both.
    path.write_text(json.dumps({
        "vocabs": {"role": ROLES},
        "nodes": [{"id": i, "role_id": ROLES[r], "text": name, "xpath": xp, "bin": {"is_visible": 1},
                   "num": {"x_norm": 0, "y_norm": n / 20, "w_norm": .1, "h_norm": .02}}
                  for n, (i, r, name, xp) in enumerate(NODES)],
        "edges": [],
    }))


@pytest.fixture
def index(tmp_path):
    g = tmp_path / "page.graph.json"
    _write_graph(g)
    return cr.load_graph_index(g)


def _target(index, xpath, text=None):
    return cr.resolve(index, xpath, "target", text, WIDGETS)


def _source(index, xpath):
    return cr.resolve(index, xpath, "source", None, WIDGETS)


# --- targets ---------------------------------------------------------------

def test_text_click_resolves_to_the_text_not_its_list_item(index):
    r = _target(index, LI + "/#text[1]", "Debra O'Connell")
    assert r["ok"] and r["node_id"] == "li_text"


def test_collapsed_text_resolves_to_the_parent_carrying_the_same_text(index):
    r = _target(index, "/html[1]/body[1]/h2[1]/#text[1]", "Founders")
    assert r["ok"] and r["node_id"] == "h2"


def test_text_missing_from_graph_never_falls_back_to_a_different_container(index):
    r = _target(index, "/html[1]/body[1]/ul[1]/li[3]/b[1]/#text[1]", "Radio:")
    assert not r["ok"] and r["reason"] == cr.REFUSE_TEXT_NOT_IN_GRAPH


def test_unnamed_element_target_is_refused(index):
    assert _target(index, LI)["reason"] == cr.REFUSE_UNNAMED
    assert _target(index, "/html[1]/body[1]/div[1]/span[1]")["reason"] == cr.REFUSE_UNNAMED


def test_named_element_target_without_text_is_accepted(index):
    r = _target(index, "/html[1]/body[1]/img[1]")
    assert r["ok"] and r["node_id"] == "img" and r["name"] == "Company logo"


def test_icon_inside_link_resolves_to_the_link(index):
    r = _target(index, "/html[1]/body[1]/a[2]/div[1]/svg[1]")
    assert r["ok"] and r["node_id"] == "icon_link"


def test_case_only_difference_from_css_text_transform_is_accepted(index):
    # DOM text "debra o'connell" rendered uppercase; the AX name keeps its own case (Codex review, 20 Oct)
    r = _target(index, LI + "/#text[1]", "DEBRA O'CONNELL")
    assert r["ok"] and r["node_id"] == "li_text"


def test_text_that_disagrees_with_the_graph_is_refused(index):
    r = _target(index, LI + "/#text[1]", "Someone Else")
    assert not r["ok"] and r["reason"] == cr.REFUSE_SNAPSHOT_MISMATCH


def test_click_outside_the_graph_is_refused(index):
    assert _target(index, "/html[1]/head[1]/title[1]")["reason"] == cr.REFUSE_NO_GRAPH_MATCH


# --- sources ---------------------------------------------------------------

def test_source_click_inside_a_link_resolves_to_the_link(index):
    r = _source(index, A + "/#text[1]")
    assert r["ok"] and r["node_id"] == "link"


def test_unnamed_control_is_a_valid_source(index):
    r = _source(index, "/html[1]/body[1]/select[1]")
    assert r["ok"] and r["node_id"] == "cbox"


def test_non_interactive_source_is_refused(index):
    assert _source(index, "/html[1]/body[1]/h2[1]")["reason"] == cr.REFUSE_NOT_WIDGET


def test_self_pair_is_refused(index):
    src = _source(index, A)
    tgt = _target(index, A)
    assert cr.check_pair(src, tgt) == cr.REFUSE_SELF_PAIR


# --- the save endpoint enforces the same rules ----------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    import web_annotator as wa
    snap = tmp_path / "data" / "page1"
    snap.mkdir(parents=True)
    _write_graph(snap / "page.graph.json")
    (snap / "snapshot.html").write_text("<html><body></body></html>")
    monkeypatch.setattr(wa, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(wa, "_GRAPH_INDEX_CACHE", {})
    monkeypatch.setattr(wa, "_SNAPSHOT_SHA_CACHE", {})
    monkeypatch.setattr(wa, "_WIDGET_ROLES", set(WIDGETS))
    c = wa.app.test_client()
    c.code = issue(c).get_json()["code"]
    return c, snap


def _save(c, source, target, target_text=None):
    return c.post("/api/annotations/page1", json={
        "source": source, "target": target, "target_text": target_text, "annotator": c.code})


def test_save_stores_the_resolved_text_node_and_fingerprints(client):
    c, snap = client
    resp = _save(c, A, LI + "/#text[1]", "Debra O'Connell")
    assert resp.status_code == 201
    import web_annotator as wa
    saved = wa.load_annotations("page1")
    assert len(saved) == 1
    gm = saved[0]["graph_mapping"]
    assert (gm["source_id"], gm["target_id"]) == ("link", "li_text")
    assert gm["target_name"] == "Debra O'Connell"
    assert len(saved[0]["graph_sha256"]) == 64 and len(saved[0]["snapshot_sha256"]) == 64


def test_save_refuses_the_old_row_for_label_case(client):
    c, snap = client
    resp = _save(c, A, LI)  # what the old client sent for a click on the list item's text
    assert resp.status_code == 422
    assert not (snap / "annotations.json").exists()


def test_save_refuses_a_self_pair(client):
    c, _ = client
    assert _save(c, A, A).status_code == 422


def test_two_clicks_on_the_same_text_are_one_annotation(client):
    c, snap = client
    assert _save(c, A, LI + "/#text[1]", "Debra O'Connell").status_code == 201
    second = _save(c, A + "/#text[1]", LI + "/#text[1]", "Debra O'Connell")
    assert second.status_code == 200 and second.get_json()["duplicate"]
    import web_annotator as wa
    assert len(wa.load_annotations("page1")) == 1


def test_resolve_endpoint_explains_a_refusal(client):
    c, _ = client
    body = c.post("/api/resolve/page1", json={"xpath": LI, "kind": "target"}).get_json()
    assert body == {"ok": False, "reason": cr.REFUSE_UNNAMED}


def test_target_refusals_use_the_approved_neutral_wording():
    # Participants see these. They say the click can't be saved and never point to another part.
    assert cr.REFUSE_NO_GRAPH_MATCH == "This spot can't be saved. Try clicking directly on the part you mean."
    assert cr.REFUSE_UNNAMED == "This part can't be saved as a target."
    assert cr.REFUSE_TEXT_NOT_IN_GRAPH == "This text can't be saved on its own."
