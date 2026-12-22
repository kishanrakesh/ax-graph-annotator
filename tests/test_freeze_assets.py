import json
from pathlib import Path
from html.parser import HTMLParser

import pytest
from test_prelaunch import participant
import web_annotator as wa


def test_stage6_csp_only_local_assets(participant):
    response = participant.get('/snapshot/page1/view?code=' + participant.code)
    rules = response.headers['Content-Security-Policy'].split('; ')
    for kind in ('img', 'font'):
        assert f"{kind}-src 'self' data:" in rules
    # Styles: local files, data:, and only the EMPTY inline <style> the freeze step leaves.
    assert "style-src 'self' data: 'sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU='" in rules
    assert "'unsafe-inline'" not in response.headers['Content-Security-Policy']


def test_stage6_freezes_nested_css_srcset_inline_and_preserves_nodes(tmp_path):
    from freeze_assets import freeze
    page = tmp_path / 'pilot'
    page.mkdir()
    (page / 'manifest.json').write_text(json.dumps({'url': 'https://origin.test/start/page'}))
    html = '''<html><head><style>.x { background: url('../bg.png') }</style>
    <link rel="stylesheet" href="/a.css"></head><body style="color:red">
    <picture><source srcset="/one.png 1x, /two.png 2x"><img src="/one.png"></picture>
    <svg><image href="/one.png"></image></svg><button>Go</button><p>Label</p></body></html>'''
    (page / 'snapshot.html').write_text(html)
    resources = {
        'https://origin.test/a.css': (b'@import "nested/b.css"; @font-face{src:url(/font.woff2)}', 'text/css'),
        'https://origin.test/nested/b.css': (b'.x{background:url(../two.png)}', 'text/css'),
        'https://origin.test/bg.png': (b'bg', 'image/png'),
        'https://origin.test/one.png': (b'one', 'image/png'),
        'https://origin.test/two.png': (b'two', 'image/png'),
        'https://origin.test/font.woff2': (b'font', 'font/woff2'),
    }
    seen = []
    def fetch(url):
        seen.append(url)
        data, mime = resources[url]
        return data, url, mime
    result = freeze(page, fetch=fetch)
    assert set(seen) == set(resources) and len(seen) == len(set(seen))
    assert result['assets'] >= 7  # includes generated inline CSS
    frozen = (page / 'snapshot.html').read_text()
    assert 'style="color:red"' not in frozen
    assert '/snapshot/pilot/assets/' in frozen
    assert '<button>Go</button><p>Label</p>' in frozen
    assert frozen.count('<style') == html.count('<style')
    for path in (page / 'assets').iterdir():
        if path.suffix == '.css':
            text = path.read_text()
            assert 'origin.test' not in text and 'url(/font' not in text
    # Local serving is restricted to the assets directory.
    assert not any(p.is_dir() for p in (page / 'assets').iterdir())


def test_stage6_failed_download_does_not_rewrite_capture(tmp_path):
    from freeze_assets import freeze
    page = tmp_path / 'pilot'; page.mkdir()
    original = '<html><body><img src="https://offline.test/image.png"></body></html>'
    (page / 'snapshot.html').write_text(original)
    def unavailable(url):
        raise OSError('network unavailable')
    with pytest.raises(OSError, match='network unavailable'):
        freeze(page, fetch=unavailable)
    assert (page / 'snapshot.html').read_text() == original
    assert not (page / 'assets').exists()


def test_stage6_local_asset_mime_and_traversal(participant):
    folder = wa.DATA_DIR / 'page1' / 'assets'; folder.mkdir()
    (folder / 'sample.css').write_text('body { color: red }')
    (folder / 'sample.woff2').write_bytes(b'font')
    response = participant.get('/snapshot/page1/assets/sample.css')
    assert response.status_code == 200 and response.mimetype == 'text/css'
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert participant.get('/snapshot/page1/assets/sample.woff2').mimetype == 'font/woff2'
    assert participant.get('/snapshot/page1/assets/../snapshot.html').status_code == 404


def test_stage6_css_escapes_imports_and_data_urls():
    from freeze_assets import rewrite_css
    seen = []
    def asset(url, base, css=False):
        seen.append((url, css))
        return 'data:text/css,local' if css else '/local/image.png'
    text = r'''/* url(https://ignore.test/a) */ @import 'nested.css' screen;
    .x { background:u\72l("im\61ge.png"); content:"url(ignore.png)"; }'''
    rewritten = rewrite_css(text, 'https://origin.test/a.css', asset)
    assert seen == [('nested.css', True), ('image.png', False)]
    assert 'content:"url(ignore.png)"' in rewritten


# Raw pilot captures only: a page that is already frozen (it has assets/, like the committed practice pages)
# can't be frozen again; freeze() refuses its local asset URLs by design.
PILOTS = sorted(p for p in (Path(__file__).resolve().parents[1] / 'data').glob('*/snapshot.html')
                if not (p.parent / 'assets').is_dir())


@pytest.mark.parametrize('snapshot', PILOTS, ids=[p.parent.name for p in PILOTS])
def test_stage6_pilot_structure_offline(snapshot, tmp_path):
    """Exercise real frozen HTML without pretending placeholder bytes are live assets."""
    import shutil
    from freeze_assets import freeze
    from snapshot_safety import inert_html
    page = tmp_path / snapshot.parent.name; page.mkdir()
    shutil.copy2(snapshot, page / 'snapshot.html')
    shutil.copy2(snapshot.parent / 'manifest.json', page / 'manifest.json')
    def placeholder(url):
        # Real dependency downloads are explicitly a separate outside-sandbox check.
        if '.css' in url or '/css' in url or '/ss/' in url or 'fonts.example.test' in url:
            return b'body{}', url, 'text/css'
        return b'placeholder-image', url, 'image/png'
    class Body(HTMLParser):
        def __init__(self, text):
            super().__init__(); self.nodes = []; self.feed(text)
        def handle_starttag(self, tag, attrs):
            if tag != 'link':  # generated sheets are the only extra elements
                self.nodes.append(tag)
        def handle_startendtag(self, tag, attrs):
            self.handle_starttag(tag, attrs)
    # Playwright's empty inspector overlay (<x-pw-glass>, in six of the eight pilots) is the one element the freeze
    # removes (test_freeze_playwright_overlay.py, 22 Dec 2026).
    before = [tag for tag in Body(inert_html(snapshot.read_text())).nodes if not tag.startswith('x-pw-')]
    freeze(page, fetch=placeholder)
    assert Body((page / 'snapshot.html').read_text()).nodes == before


def test_stage6_srcset_preserves_url_commas_and_data(tmp_path):
    from freeze_assets import Freezer
    seen = []
    def fetch(url):
        seen.append(url)
        return b'png', url, 'image/png'
    parser = Freezer('p', tmp_path, 'https://origin.test/', fetch)
    result = parser.srcset('data:image/png;base64,YQ== 1x, /image,w=500.png 2x')
    assert result.startswith('data:image/png;base64,YQ== 1x, ')
    assert result.endswith(' 2x')
    assert seen == ['https://origin.test/image,w=500.png']


def test_stage6_trusted_overlay_styles_are_external(participant):
    css = participant.get('/static/annotation_overlay.css')
    assert css.status_code == 200 and css.mimetype == 'text/css'
    assert '@keyframes slideIn' in css.text
    script = participant.get('/static/annotator.js').text
    assert 'style.href = "/static/annotation_overlay.css"' in script
    assert 'createElement("style")' not in script and 'style="' not in script


def test_stage6_frozen_style_element_stays_empty_and_csp_admits_only_that(tmp_path):
    # Its CSS moves to a frozen file. The <style> node stays, so no XPath shifts, and it is
    # empty; the snapshot CSP must admit exactly that empty element, or Chromium blocks it and
    # logs a violation on every frozen page (found by the browser run outside the sandbox, 2 Dec 2026).
    import base64, hashlib, re
    import snapshot_safety
    from freeze_assets import freeze
    page = tmp_path / 'pilot'
    page.mkdir()
    (page / 'manifest.json').write_text(json.dumps({'url': 'https://origin.test/start/page'}))
    (page / 'snapshot.html').write_text('<html><head><style media="screen">p { color: red }</style>'
                                        '</head><body><p>x</p></body></html>')
    def no_network(url):
        raise AssertionError('unexpected fetch: ' + url)
    freeze(page, fetch=no_network)
    frozen = (page / 'snapshot.html').read_text()
    assert re.findall(r'<style\b[^>]*>(.*?)</style>', frozen, re.S) == ['']
    assert re.search(r'<link rel="stylesheet" href="/snapshot/pilot/assets/[0-9a-f]+\.css" media="screen">', frozen)
    empty = "'sha256-" + base64.b64encode(hashlib.sha256(b'').digest()).decode() + "'"
    style_rule = [r for r in snapshot_safety.CSP.split('; ') if r.startswith('style-src ')]
    assert style_rule == ["style-src 'self' data: " + empty]
