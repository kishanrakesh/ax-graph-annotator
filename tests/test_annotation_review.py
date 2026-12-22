from consent_helpers import issue
"""Final review regressions for recapture, exact restore and long-page costs."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import playwright
import pytest

from test_guided_walk import client, SOURCE, save_pair, write_page, review, complete, walk
import web_annotator as wa

REPO = Path(__file__).resolve().parents[1]
NODE = Path(playwright.__file__).parent / "driver" / "node"


def test_review_recapture_reusing_ids_does_not_restore_or_deduplicate_old_pairs(client):
    assert save_pair(client).status_code == 201
    path = wa.DATA_DIR / "page1" / "snapshot.html"
    path.write_text(path.read_text() + "<!-- new frozen capture -->")
    assert client.get(f"/api/annotations/page1?code={client.code}").json == []
    assert save_pair(client).status_code == 201
    assert len(wa.load_annotations("page1")) == 2  # History remains in SQLite.
    assert len(client.get(f"/api/annotations/page1?code={client.code}").json) == 1
    assert walk(client).json["sources"][0]["target_count"] == 1


def test_review_hash_cache_distinguishes_data_roots_with_equal_mtimes(tmp_path, monkeypatch):
    first, second = tmp_path / "one", tmp_path / "two"
    write_page(first / "page1")
    shutil.copytree(first, second)
    graph = second / "page1" / "page.graph.json"
    graph.write_text(graph.read_text().replace('"Label"', '"Other"'))
    snapshot = second / "page1" / "snapshot.html"
    snapshot.write_text(snapshot.read_text().replace("Label", "Other"))
    for name in ("page.graph.json", "snapshot.html"):
        stamp = (first / "page1" / name).stat()
        os.utime(second / "page1" / name, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    monkeypatch.setattr(wa, "DATA_DIR", first)
    before = wa.fingerprints("page1")
    monkeypatch.setattr(wa, "DATA_DIR", second)
    after = wa.fingerprints("page1")
    assert before["graph_sha256"] != after["graph_sha256"]
    assert before["snapshot_sha256"] != after["snapshot_sha256"]
    assert wa.graph_index("page1").nodes["target"]["name"] == "Other"


def test_review_walk_reads_pairs_in_bulk_instead_of_per_source(client, monkeypatch):
    path = wa.DATA_DIR / "page1" / "page.graph.json"
    graph = json.loads(path.read_text())
    source = next(n for n in graph["nodes"] if n["id"] == "source")
    for index in range(100):
        graph["nodes"].append({**source, "id": f"extra{index}", "xpath": f"/html[1]/body[1]/button[{index+3}]"})
    path.write_text(json.dumps(graph))
    calls = []
    original = wa.load_annotations
    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(wa, "load_annotations", counted)
    assert walk(client).status_code == 200
    assert len(calls) <= 3, "Read records once per page, not once for every source"


@pytest.mark.parametrize("script,scenario", [("annotation_failures.cjs", "restore"), ("guided_checks.cjs", "")])
def test_review_exact_restore_and_serialized_walk_actions(script, scenario):
    code = "annotator.js" if scenario else "guided_walk.js"
    result = subprocess.run([str(NODE), str(REPO / "tests/js" / script),
                             str(REPO / "app" / code), scenario], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("scenario", ["refresh", "lost", "full", "refused"])
def test_walk_panel_separates_unconfirmed_saves_from_failed_refreshes(scenario):
    result = subprocess.run([str(NODE), str(REPO / "tests/js/walk_messages.cjs"),
                             str(REPO / "app/guided_walk.js"), scenario], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_review_export_refuses_capture_changed_while_copying(client, tmp_path, monkeypatch):
    for _ in range(3):
        client.code = issue(client).json["code"]
        assert review(client).status_code == 200
        assert review(client, "later", "none").status_code == 200
        assert complete(client).status_code == 200
    from export_annotations import export
    original = shutil.copy2
    def changing_copy(source, dest, *args, **kwargs):
        if Path(source).name == "snapshot.html":
            Path(source).write_text(Path(source).read_text() + "<!-- changed -->")
        return original(source, dest, *args, **kwargs)
    monkeypatch.setattr(shutil, "copy2", changing_copy)
    output = tmp_path / "bad-export"
    with pytest.raises(ValueError, match="changed during export"):
        export(wa.DATA_DIR, output, ["page1"])
    assert not output.exists()
