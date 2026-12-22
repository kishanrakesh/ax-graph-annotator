from consent_helpers import issue
"""Real worker processes exercise SQLite recovery without any network server."""
import multiprocessing
from pathlib import Path
import subprocess

import pytest
import playwright
from werkzeug.test import EnvironBuilder

from test_guided_walk import client, SOURCE, TARGET, save_pair, review, walk
import web_annotator as wa

REPO = Path(__file__).resolve().parents[1]
NODE = Path(playwright.__file__).parent / "driver" / "node"


def worker_save(data_dir, code, start, messages, stop_before_commit=False):
    wa.DATA_DIR = Path(data_dir)
    wa._GRAPH_INDEX_CACHE = {}
    wa._SNAPSHOT_SHA_CACHE = {}
    if stop_before_commit:
        def interrupted(*args):
            messages.put("written-uncommitted")
            start.wait(20)
            raise RuntimeError("Worker should have been killed")
        wa.save_walks = interrupted
    else:
        messages.put("ready")
        start.wait(10)
    c = wa.app.test_client()
    response = c.post("/api/annotations/page1", json={"annotator": code, "source": SOURCE, "target": TARGET})
    messages.put(response.status_code)


def test_c14_two_independent_workers_keep_both_peoples_saves(client):
    other = issue(client).json["code"]
    context = multiprocessing.get_context("fork")
    start, messages = context.Event(), context.Queue()
    workers = [context.Process(target=worker_save, args=(str(wa.DATA_DIR), code, start, messages))
               for code in (client.code, other)]
    try:
        for process in workers:
            process.start()
        assert [messages.get(timeout=10) for _ in workers] == ["ready", "ready"]
        start.set()
        assert [messages.get(timeout=10) for _ in workers] == [201, 201]
        for process in workers:
            process.join(timeout=10)
            assert process.exitcode == 0
    finally:
        for process in workers:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5)
    assert {a["annotator"] for a in wa.load_annotations("page1")} == {client.code, other}
    assert len(client.get(f"/api/annotations/page1?code={client.code}").json) == 1


def test_c14_killed_worker_rolls_back_pair_and_review_together(client):
    assert review(client, state="none").status_code == 200
    context = multiprocessing.get_context("fork")
    start, messages = context.Event(), context.Queue()
    process = context.Process(target=worker_save, args=(str(wa.DATA_DIR), client.code, start, messages, True))
    try:
        process.start()
        assert messages.get(timeout=10) == "written-uncommitted"
        process.kill()
        process.join(timeout=10)
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=5)
    assert wa.load_annotations("page1") == []
    assert walk(client).json["sources"][0]["state"] == "none"
    assert save_pair(client).status_code == 201
    assert save_pair(client).json["duplicate"]
    assert len(wa.load_annotations("page1")) == 1


def test_c14_lost_response_after_commit_can_be_retried_without_duplicate(client):
    builder = EnvironBuilder(path="/api/annotations/page1", method="POST", json={
        "annotator": client.code, "source": SOURCE, "target": TARGET})
    def lost_connection(status, headers, exc_info=None):
        raise BrokenPipeError("Participant disconnected before response")
    try:
        with pytest.raises(BrokenPipeError):
            wa.app.wsgi_app(builder.get_environ(), lost_connection)
    finally:
        builder.close()
    assert len(wa.load_annotations("page1")) == 1
    response = save_pair(client)
    assert response.status_code == 200 and response.json["duplicate"]
    assert len(wa.load_annotations("page1")) == 1


@pytest.mark.parametrize("scenario", ["delete", "save"])
def test_c14_browser_bookkeeping_waits_for_acknowledgement(scenario):
    result = subprocess.run([str(NODE), str(REPO / "tests/js/annotation_failures.cjs"),
                             str(REPO / "app/annotator.js"), scenario], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
