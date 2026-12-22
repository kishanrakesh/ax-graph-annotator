from consent_helpers import issue
"""Small frozen pages make walk order, saved states and completion inspectable."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))
import web_annotator as wa

SOURCE = "/html[1]/body[1]/button[1]"
TARGET = "/html[1]/body[1]/p[1]"


def write_page(page):
    page.mkdir(parents=True, exist_ok=True)
    (page / "snapshot.html").write_text(
        '<html><body><button>Go</button><p>Label</p><a href="/away">Later</a></body></html>')
    roles = {"button": 1, "link": 2, "statictext": 3}
    def node(nid, role, name, xpath, y, x=0, visible=1):
        return {"id": nid, "role_id": roles[role], "text": name, "xpath": xpath,
                "bin": {"is_visible": visible},
                "num": {"x_norm": x, "y_norm": y, "w_norm": .1, "h_norm": .02}}
    graph = {"vocabs": {"role": roles}, "nodes": [
        node("later", "link", "Later", "/html[1]/body[1]/a[1]", .9),
        node("source", "button", "", SOURCE, .1),
        node("target", "statictext", "Label", TARGET, .2),
        node("hidden", "button", "Hidden", "/html[1]/body[1]/button[2]", 0, visible=0),
        node("missing", "button", "Missing path", "", 0),
    ], "edges": []}
    (page / "page.graph.json").write_text(json.dumps(graph))


@pytest.fixture
def client(tmp_path, monkeypatch):
    write_page(tmp_path / "data" / "page1")
    monkeypatch.setattr(wa, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(wa, "APP_DIR", REPO / "app")
    monkeypatch.setattr(wa, "_GRAPH_INDEX_CACHE", {})
    monkeypatch.setattr(wa, "_SNAPSHOT_SHA_CACHE", {})
    c = wa.app.test_client()
    c.code = issue(c).get_json()["code"]
    return c


def walk(c):
    return c.get(f"/api/walk/page1?code={c.code}")


def test_c9_walk_lists_all_visible_widgets_in_page_order_including_unnamed(client):
    response = walk(client)
    assert response.status_code == 200
    assert [(s["node_id"], s["name"]) for s in response.json["sources"]] == [
        ("source", ""), ("later", "Later")]
    assert client.get("/api/walk/page1").status_code == 403
    assert client.get(f"/api/walk/missing?code={client.code}").status_code == 404


def test_c9_shell_loads_walk_controls_and_source_highlighter(client):
    shell = client.get("/annotate/page1").text
    assert 'id="walk-panel"' in shell and '/static/guided_walk.js' in shell
    script = client.get("/static/annotator.js").text
    assert "window.selectGuidedSource =" in script


def review(c, source_id="source", state="none", **extra):
    hashes = walk(c).json
    return c.post("/api/walk/page1", json={
        "code": c.code, "source_id": source_id, "state": state,
        "graph_sha256": hashes.get("graph_sha256", "unavailable"),
        "snapshot_sha256": hashes.get("snapshot_sha256", "unavailable"), **extra})


def save_pair(c):
    return c.post("/api/annotations/page1", json={
        "annotator": c.code, "source": SOURCE, "target": TARGET})


def test_c10_states_are_explicit_private_and_restored(client):
    assert review(client, state="unsure").status_code == 200
    assert walk(client).json["sources"][0]["state"] == "unsure"
    assert review(client, "later", "none").status_code == 200
    # A new HTTP client with the same return code resumes the same decisions.
    resumed = wa.app.test_client()
    resumed.code = client.code
    assert [s["state"] for s in walk(resumed).json["sources"]] == ["unsure", "none"]
    resumed.code = issue(resumed).json["code"]
    assert all(s["state"] == "unfinished" for s in walk(resumed).json["sources"])


def test_c10_review_requires_targets_and_label_edits_reopen_source(client):
    assert review(client, state="targets").status_code == 422
    assert review(client).status_code == 200
    assert save_pair(client).status_code == 201
    assert walk(client).json["sources"][0]["state"] == "unfinished"
    assert review(client, state="none").status_code == 422
    assert review(client, state="unsure").status_code == 422
    assert review(client, state="targets").status_code == 200
    assert walk(client).json["sources"][0]["target_count"] == 1
    assert client.delete("/api/annotations/page1", json={
        "annotator": client.code, "source": SOURCE, "target": TARGET}).status_code == 200
    assert walk(client).json["sources"][0]["state"] == "unfinished"


def test_c10_rejects_invalid_or_stale_reviews(client):
    assert review(client, state="invented").status_code == 422
    assert review(client, source_id="hidden").status_code == 422
    assert review(client, code="ZZZZ-ZZZZ").status_code == 403
    assert review(client, graph_sha256="old").status_code == 409


def test_c11_jump_and_resume_restore_position_without_reviewing(client):
    assert review(client, current_source="later").status_code == 200
    resumed = wa.app.test_client()
    resumed.code = client.code
    body = walk(resumed).json
    assert body["current_source"] == "later"
    assert body["reviewed"] == 0 and body["total"] == 2
    assert review(client, "later", "unsure").status_code == 200
    assert walk(resumed).json["reviewed"] == 1
    assert review(client, current_source="source").status_code == 200
    assert walk(resumed).json["current_source"] == "source"
    assert walk(resumed).json["reviewed"] == 1


def test_c11_without_saved_cursor_review_selects_first_unfinished_source(client):
    assert walk(client).json["current_source"] == "source"
    assert save_pair(client).status_code == 201
    saved = walk(client).json
    assert saved["current_source"] == "source"
    assert saved["sources"][0]["state"] == "unfinished"
    assert saved["sources"][0]["target_count"] == 1
    assert saved["reviewed"] == 0

    # An answer never moves the walk: it stays on the element just answered.
    assert review(client, state="targets").status_code == 200
    reviewed = walk(client).json
    assert reviewed["current_source"] == "source"
    assert [s["state"] for s in reviewed["sources"]] == ["targets", "unfinished"]
    assert reviewed["reviewed"] == 1

    # Explicit navigation overrides the fallback without changing reviews.
    assert review(client, current_source="source").status_code == 200
    assert walk(client).json["current_source"] == "source"
    assert walk(client).json["reviewed"] == 1
    assert review(client, current_source="later").status_code == 200
    assert review(client, "later", "none").status_code == 200
    finished = walk(client).json
    assert finished["current_source"] == "later"
    assert finished["reviewed"] == 2


def test_c11_shell_has_a_source_checklist_and_progress(client):
    shell = client.get("/annotate/page1").text
    assert 'id="walk-checklist"' in shell and 'id="walk-progress"' in shell


def complete(c, **extra):
    body = walk(c).json
    return c.post("/api/walk/page1/complete", json={"code": c.code,
        "graph_sha256": body["graph_sha256"], "snapshot_sha256": body["snapshot_sha256"], **extra})


def test_c12_partial_pairs_never_fill_a_completion_slot(client):
    assert save_pair(client).status_code == 201
    assert client.get("/api/coverage/page1").json["n_annotators"] == 0
    assert complete(client).status_code == 422
    assert review(client, state="targets").status_code == 200
    assert complete(client).status_code == 422
    assert review(client, "later", "none").status_code == 200
    assert complete(client).json == {"success": True, "completed": True, "counted": True}


def test_c12_first_three_complete_walks_count_even_without_pairs(client):
    codes = []
    for _ in range(4):  # All four start before the page fills.
        client.code = issue(client).json["code"]
        codes.append(client.code)
        assert review(client, state="none").status_code == 200
    for index, code in enumerate(codes):
        client.code = code
        assert review(client, "later", "unsure").status_code == 200
        result = complete(client)
        assert result.status_code == 200
        assert result.json["counted"] == (index < 3)
        assert complete(client).json == result.json  # Retry cannot take another slot.
    coverage = client.get("/api/coverage/page1")
    assert coverage.json["n_annotators"] == 3 and coverage.json["n_completions"] == 4
    assert coverage.json["remaining"] == 0
    assert all(code not in coverage.text for code in codes)
    assert complete(client, graph_sha256="old").status_code == 409
    # Editing a counted walk reopens it; the next valid completion fills its place.
    client.code = codes[0]
    assert review(client, state="unfinished").status_code == 200
    assert not walk(client).json["completed"]
    client.code = codes[3]
    assert walk(client).json["counted"]


def test_c12_research_labels_use_only_first_three_complete_codes(client):
    codes = []
    for _ in range(4):  # All four start before the page fills.
        client.code = issue(client).json["code"]
        codes.append(client.code)
        assert save_pair(client).status_code == 201
    for code in codes:
        client.code = code
        assert review(client, state="targets").status_code == 200
        assert review(client, "later", "none").status_code == 200
        assert complete(client).status_code == 200
    assert {a["annotator"] for a in wa.counted_annotations("page1")} == set(codes[:3])


def test_c13_live_writes_use_sqlite_and_one_save_transaction(client, monkeypatch):
    database_path = wa.DATA_DIR / "annotations.sqlite3"
    assert database_path.exists()
    import annotation_store
    statements = []
    original = annotation_store.connect
    def traced(data_dir):
        db = original(data_dir)
        db.set_trace_callback(statements.append)
        return db
    monkeypatch.setattr(annotation_store, "connect", traced)
    assert save_pair(client).status_code == 201
    assert statements.count("BEGIN IMMEDIATE") == 1
    assert statements.count("COMMIT") == 1
    assert not (wa.DATA_DIR / "_study_codes.json").exists()
    assert not (wa.DATA_DIR / "page1" / "annotations.json").exists()
    assert not (wa.DATA_DIR / "page1" / "_walks.json").exists()
    with sqlite3.connect(database_path) as db:
        assert db.execute("SELECT count(*) FROM annotations").fetchone()[0] == 1
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    # Reopen via another request/connection, preserving exact graph mapping.
    saved = client.get(f"/api/annotations/page1?code={client.code}").json
    assert saved[0]["graph_mapping"]["source_id"] == "source"


def test_c13_legacy_json_is_imported_once_and_never_rewritten(tmp_path, monkeypatch):
    data = tmp_path / "legacy"
    write_page(data / "page1")
    code = "AAAA-AAAA"
    codes = data / "_study_codes.json"
    pairs = data / "page1" / "annotations.json"
    codes.write_text(json.dumps({code: {"issued_at": "before"}}))
    legacy = [{"annotator": code, "source": "/old", "target": "/label", "extra": {"keep": True}}]
    pairs.write_text(json.dumps(legacy))
    original = pairs.read_bytes()
    monkeypatch.setattr(wa, "DATA_DIR", data)
    c = wa.app.test_client()
    assert c.get(f"/api/annotations/page1?code={code}").status_code == 200
    assert wa.load_annotations("page1", code) == legacy
    assert (data / "annotations.sqlite3").exists()
    assert pairs.read_bytes() == original
    # The next request must read the database, not re-import changed legacy JSON.
    pairs.write_text("[]")
    assert c.get(f"/api/annotations/page1?code={code}").json == []  # No current-capture fingerprints.
    assert wa.load_annotations("page1", code) == legacy
    new_code = issue(c).json["code"]
    assert new_code not in json.loads(codes.read_text())


def test_c13_invalid_legacy_file_aborts_import_instead_of_losing_records(tmp_path, monkeypatch):
    data = tmp_path / "broken"
    write_page(data / "page1")
    (data / "_study_codes.json").write_text('{"AAAA-AAAA": {}}')
    (data / "page1" / "annotations.json").write_text("not json")
    monkeypatch.setattr(wa, "DATA_DIR", data)
    assert wa.app.test_client().get("/api/annotations/page1?code=AAAA-AAAA").status_code == 500
    with sqlite3.connect(data / "annotations.sqlite3") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 0
        assert not db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()


def test_c13_export_freezes_first_three_completions_for_the_model(client, tmp_path):
    codes = []
    for _ in range(4):  # All four start before the page fills.
        client.code = issue(client).json["code"]
        codes.append(client.code)
        assert save_pair(client).status_code == 201
    for code in codes:
        client.code = code
        assert review(client, state="targets").status_code == 200
        assert review(client, "later", "none").status_code == 200
        assert complete(client).status_code == 200
    from export_annotations import export
    dest = tmp_path / "model-input"
    assert export(wa.DATA_DIR, dest, ["page1"]) == ["page1"]
    records = json.loads((dest / "page1" / "annotations.json").read_text())
    assert {a["annotator"] for a in records} == set(codes[:3])
    with pytest.raises(ValueError, match="already exists"):
        export(wa.DATA_DIR, dest, ["page1"])


def page_card(c, code=None):
    listing = c.get(f"/api/snapshots?code={code or c.code}").json
    return next((p for p in listing if p["id"] == "page1"), None)


def test_page_list_shows_only_the_codes_own_count(client):
    first = client.code
    assert save_pair(client).status_code == 201
    client.code = issue(client).json["code"]
    card = page_card(client)
    assert card["my_annotation_count"] == 0
    assert not any("total" in key for key in card), "Other participants' work is never counted out"
    assert page_card(client, first)["my_annotation_count"] == 1
    assert "total_annotation_count" not in client.get("/").text


def test_full_page_is_hidden_and_refused_for_codes_without_work(client):
    newcomer = issue(client).json["code"]  # Enroll before all study pages fill.
    early = client.code
    assert review(client, state="none").status_code == 200  # Starts before the page fills.
    finishers = []
    for _ in range(3):
        client.code = issue(client).json["code"]
        finishers.append(client.code)
        assert review(client, state="none").status_code == 200
        assert review(client, "later", "unsure").status_code == 200
        assert complete(client).json["counted"]
    # A code with no work no longer sees the full page and cannot start it.
    assert page_card(client, newcomer) is None
    client.code = newcomer
    refused = walk(client)
    assert refused.status_code == 409 and refused.json["error"] == wa.PAGE_FULL
    assert save_pair(client).json["error"] == wa.PAGE_FULL
    assert review(client).json["error"] == wa.PAGE_FULL
    assert review(client, current_source="later").json["error"] == wa.PAGE_FULL
    assert wa.load_annotations("page1", newcomer) == [] and newcomer not in wa.load_walks("page1")
    # Editing a counted walk withdraws its completion, so the page needs an annotator again.
    client.code = finishers[0]
    assert review(client, state="unfinished").status_code == 200
    assert page_card(client, newcomer) is not None
    assert review(client, state="none").status_code == 200
    assert complete(client).json["counted"]
    assert page_card(client, newcomer) is None
    # Work saved before the page filled stays open: listed, loadable, completable, not counted.
    assert page_card(client, early) is not None
    client.code = early
    assert walk(client).status_code == 200
    assert review(client, "later", "unsure").status_code == 200
    assert complete(client).json == {"success": True, "completed": True, "counted": False}


def test_empty_page_list_speaks_to_participants(client):
    # Once every page is full the list is empty; participants must not see developer steps.
    page = client.get("/").text
    assert "No pages need annotators right now." in page
    assert "run_pipeline" not in page and "No Snapshots Available" not in page
