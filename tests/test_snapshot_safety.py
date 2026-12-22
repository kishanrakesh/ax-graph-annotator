from html.parser import HTMLParser
from pathlib import Path
import subprocess

import playwright

from test_guided_walk import client
import web_annotator as wa

REPO = Path(__file__).resolve().parents[1]
NODE = Path(playwright.__file__).parent / "driver" / "node"
HOSTILE = '''<!doctype html><html><head>
<meta HTTP-EQUIV="refresh" content="0;url=/escaped"><base href="https://example.invalid/" target="_top">
<script>parent.snapshotRan = true; location = '/escaped';</script><script src="/evil.js"></script>
</head><body onload="parent.snapshotRan = true"><button>Go</button><p>Label</p>
<a href="/escaped" target="_top" ping="/track">Later</a>
<form action="/escaped"><input formaction="/escaped" autofocus><button>Submit</button></form>
<svg><a xlink:href="javascript:alert(1)">SVG link</a><set attributeName="href" to="/escaped"></set>
<use href="#symbol"></use></svg><iframe src="/escaped" srcdoc="&lt;script&gt;alert(1)&lt;/script&gt;"></iframe>
<object data="/escaped"></object><embed src="/escaped">
<div>first<script>inert separator</script>second<span>third</span>fourth</div></body></html>'''


class Structure(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.tags, self.text = [], []
        self.feed(text)
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
    def handle_data(self, data):
        self.text.append(data)


def test_c16_snapshot_is_inert_before_parent_code_can_run(client):
    (wa.DATA_DIR / "page1" / "snapshot.html").write_text(HOSTILE)
    response = client.get(f"/snapshot/page1/view?code={client.code}")
    assert response.status_code == 200
    csp = response.headers.get("Content-Security-Policy", "")
    assert "sandbox allow-same-origin" in csp and "allow-scripts" not in csp
    for rule in ("script-src 'none'", "object-src 'none'", "frame-src 'none'", "form-action 'none'", "base-uri 'none'"):
        assert rule in csp
    parsed = Structure(response.text)
    for tag, attrs in parsed.tags:
        assert not any(name.startswith("on") for name in attrs)
        assert not set(attrs) & {"http-equiv", "action", "formaction", "target", "srcdoc", "ping"}
        if tag in {"a", "base"}:
            assert not set(attrs) & {"href", "xlink:href"}
        if tag in {"script", "iframe", "object", "embed"}:
            assert not set(attrs) & {"src", "data"}
        if tag == "script":
            assert attrs["type"] == "application/x-ax-graph-inert"
        if tag == "set":
            assert "attributename" not in attrs and "to" not in attrs
    # No nodes/text are deleted: script separators still keep text numbering.
    original = Structure(HOSTILE)
    assert [t for t, attrs in parsed.tags] == [t for t, attrs in original.tags]
    assert parsed.text == original.text
    assert client.code not in response.text and "startSnapshotAnnotator" not in response.text


def test_c16_trusted_annotator_lives_in_the_parent_not_the_snapshot(client):
    shell = client.get("/annotate/page1").text
    assert 'sandbox="allow-same-origin"' in shell
    assert "allow-scripts" not in shell and "allow-forms" not in shell
    assert '<script src="/static/annotation_api.js">' in shell
    assert '<script src="/static/annotator.js">' in shell
    response = client.get("/static/annotation_api.js")
    assert response.status_code == 200
    result = subprocess.run([str(NODE), str(REPO / "tests/js/api_checks.cjs"),
                             str(REPO / "app/annotation_api.js")], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
