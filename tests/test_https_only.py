"""
HTTPS only, and no cross-site API access (DMT's software review questions, 10 Nov 2026).

Heroku's router ends TLS and tells the app the visitor's scheme in X-Forwarded-Proto. A plain-http
visit is sent to the same address on https (308, so a POST stays a POST and never runs over http),
every https reply tells the browser to use only https from then on (HSTS), and no other website gets
permission to read the API: the tool's own pages only ever call their own address.

Run:  .venv/bin/python -m pytest tests/test_https_only.py -q
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))

import web_annotator as wa  # noqa: E402

SITE = "https://study.test"
PLAIN_SITE = "http://study.test"
PLAIN = {"X-Forwarded-Proto": "http"}
SECURE = {"X-Forwarded-Proto": "https"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    page = tmp_path / "data" / "page1"
    page.mkdir(parents=True)
    (page / "snapshot.html").write_text("<html><body><p>hi</p></body></html>")
    monkeypatch.setattr(wa, "DATA_DIR", tmp_path / "data")
    return wa.app.test_client()


def test_plain_http_is_sent_to_the_same_address_on_https(client):
    r = client.get("/api/coverage?x=1", base_url=PLAIN_SITE, headers=PLAIN)
    assert r.status_code == 308
    assert r.headers["Location"] == SITE + "/api/coverage?x=1"


def test_a_post_over_plain_http_is_redirected_before_it_runs(client):
    before = set(wa._load_codes())
    r = client.post("/api/code", base_url=PLAIN_SITE, headers=PLAIN)
    assert r.status_code == 308
    assert r.headers["Location"] == SITE + "/api/code"
    assert set(wa._load_codes()) == before


def test_https_replies_tell_the_browser_to_stay_on_https(client):
    r = client.get("/", base_url=SITE, headers=SECURE)
    assert r.status_code == 200
    assert r.headers.get("Strict-Transport-Security") == "max-age=31536000"


def test_local_runs_without_heroku_are_unchanged(client):
    r = client.get("/", base_url="http://localhost:5000")
    assert r.status_code == 200
    assert "Location" not in r.headers


@pytest.mark.parametrize("method", ["GET", "OPTIONS"])
def test_other_websites_get_no_permission_to_read_the_api(client, method):
    r = client.open("/api/coverage", method=method, base_url=SITE,
                    headers={**SECURE, "Origin": "https://other.test", "Access-Control-Request-Method": "GET"})
    assert "Access-Control-Allow-Origin" not in r.headers
