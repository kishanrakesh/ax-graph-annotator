from consent_helpers import issue
"""Run real click handlers with Node, plus the existing API on both backends.

The DOM stand-in checks state and request bookkeeping; Playwright separately
checks actual hit testing, text resolution, layout and navigation.
"""
from pathlib import Path
import subprocess

import playwright
import pytest

from test_heroku_backends import backend, postgres_url, postgres_server
from test_guided_walk import SOURCE, TARGET, save_pair, walk, review
import web_annotator as wa

REPO = Path(__file__).resolve().parents[1]
NODE = Path(playwright.__file__).parent / "driver" / "node"


@pytest.mark.parametrize("scenario", [
    "plain", "remove", "control", "meta", "shift", "double", "boundary",
    "restored", "resolved", "refused", "save_failure", "delete_failure",
    "refresh_failure", "reason_full_stop", "busy", "keys", "inert", "manual",
])
def test_guided_click_handlers(scenario):
    result = subprocess.run([str(NODE), str(REPO / "tests/js/guided_click.cjs"),
                             str(REPO / "app/annotator.js"), scenario],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_target_delete_persists_privately_and_reopens_review_on_both_backends(backend):
    client, _ = backend
    assert save_pair(client).status_code == 201
    assert review(client, state="targets").status_code == 200
    other = wa.app.test_client()
    other.code = issue(other).json["code"]
    assert save_pair(other).status_code == 201
    assert client.delete("/api/annotations/page1", json={
        "annotator": client.code, "source": SOURCE, "target": TARGET}).status_code == 200
    resumed = wa.app.test_client()
    resumed.code = client.code
    assert resumed.get(f"/api/annotations/page1?code={client.code}").json == []
    assert walk(resumed).json["sources"][0]["state"] == "unfinished"
    assert walk(resumed).json["sources"][0]["target_count"] == 0
    assert len(other.get(f"/api/annotations/page1?code={other.code}").json) == 1
