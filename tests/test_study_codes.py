from consent_helpers import issue
"""
Study-code privacy tests (Stage 2 tool repair, 2026-10-20; decided: random codes, no name-to-code list).

The defect: the server returned EVERY annotator's labels when the annotator parameter was omitted
(GET /api/annotations/<page>), accepted any free-typed name, and listed annotator names in /api/coverage.
Now a server-issued code is required, and each code only ever sees its own records.

Run:  .venv/bin/python -m pytest tests/test_study_codes.py -q
"""

import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))

import web_annotator as wa  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    page = tmp_path / "data" / "page1"
    page.mkdir(parents=True)
    (page / "snapshot.html").write_text("<html><body><p>hi</p></body></html>")
    (page / "annotations.json").write_text(json.dumps([
        {"source": "/a", "target": "/b", "annotator": "AAAA-AAAA"},
        {"source": "/c", "target": "/d", "annotator": "BBBB-BBBB"},
    ]))
    (tmp_path / "data" / "_study_codes.json").write_text(json.dumps({"AAAA-AAAA": {}, "BBBB-BBBB": {}}))
    monkeypatch.setattr(wa, "DATA_DIR", tmp_path / "data")
    return wa.app.test_client()


def test_issued_code_has_the_expected_shape_and_stores_no_name(client, tmp_path):
    code = issue(client).get_json()["code"]
    assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", code)
    stored = wa._load_codes()
    assert code in stored and set(stored[code]) == {"issued_at", "consented"}


def test_annotations_without_a_code_return_nothing(client):
    resp = client.get("/api/annotations/page1")
    assert resp.status_code == 403
    assert "annotator" not in resp.get_data(as_text=True)


def test_a_code_sees_only_its_own_annotations(client):
    mine = client.get("/api/annotations/page1?code=aaaa aaaa").get_json()
    assert [a["annotator"] for a in mine] == ["AAAA-AAAA"]


def test_an_unissued_code_is_refused_everywhere(client):
    assert client.get("/api/annotations/page1?code=ZZZZ-ZZZZ").status_code == 403
    assert client.post("/api/annotations/page1", json={"source": "/a", "target": "/b",
                                                      "annotator": "ZZZZ-ZZZZ"}).status_code == 403
    assert client.delete("/api/annotations/page1", json={"source": "/a", "target": "/b",
                                                        "annotator": "ZZZZ-ZZZZ"}).status_code == 403
    assert client.get("/snapshot/page1/view?code=ZZZZ-ZZZZ").status_code == 403


def test_a_code_cannot_delete_someone_elses_annotation(client, tmp_path):
    resp = client.delete("/api/annotations/page1", json={"source": "/c", "target": "/d", "annotator": "AAAA-AAAA"})
    assert resp.status_code == 404
    assert len(wa.load_annotations("page1")) == 2


def test_coverage_counts_annotators_without_revealing_their_codes(client):
    body = client.get("/api/coverage/page1").get_data(as_text=True)
    # Two partial legacy pair lists do not establish two completed walks (C12).
    assert json.loads(body)["n_annotators"] == 0
    assert "AAAA" not in body and "BBBB" not in body


def test_view_is_inert_and_still_requires_a_valid_code(client):
    page = client.get("/snapshot/page1/view?code=AAAA-AAAA")
    assert page.status_code == 200
    assert "script-src 'none'" in page.headers["Content-Security-Policy"]
    assert "AAAA-AAAA" not in page.text
