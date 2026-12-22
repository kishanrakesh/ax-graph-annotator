"""Freezer bugs found by freezing the 35 study captures (launch build, 22 Dec 2026). Each stopped a capture's freeze
in either mode, though the browser reads the same page without trouble:
- example.test serves its stylesheets gzipped without being asked, and the freezer kept the compressed bytes;
- `input[type=url]` (example.test, example.test, example.test) is a plain word in a selector, not url();
- example.test's markup leaves url( open at the end of a style attribute, which CSS reads to the end;
- real fonts and images came with a type the freezer didn't list (font/opentype, application/font-woff2, no
  Content-Type at all), so even the tolerant mode skipped 226 fonts that are still online;
- example.test's screenshot names hold a narrow no-break space, which urllib can't send unencoded;
- example.test's stylesheet names images by absolute addresses with "styles/../images/" in them; a browser resolves
  the "..", but the freezer sent the address as written and its host refused it (403)."""
import gzip
import json
import sys
import threading
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))
from freeze_assets import freeze, rewrite_css  # noqa: E402


@pytest.fixture
def encoded_site():
    """A local site that compresses every response whatever the request asked for, as example.test does."""
    files = {'/gz.css': (gzip.compress(b'p { background: url(/gz.png) }'), 'text/css', 'gzip'),
             '/gz.png': (gzip.compress(b'\x89PNG-gzipped'), 'image/png', 'gzip'),
             '/zl.css': (zlib.compress(b'p { color: red }'), 'text/css', 'deflate'),
             '/raw.css': (zlib.compress(b'q { color: blue }')[2:-4], 'text/css', 'deflate'),
             '/br.css': (b'\x0b\x02\x80p{}\x03', 'text/css', 'br'),
             '/Screenshot%E2%80%AFPM.png': (b'\x89PNG\r\n\x1a\nshot', 'image/png', 'identity')}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body, mime, coding = files[self.path]
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Encoding', coding)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    try:
        server = HTTPServer(('127.0.0.1', 0), Handler)
    except PermissionError:
        pytest.skip("UNVERIFIED: local HTTP server socket is blocked")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()


def page_with(tmp_path, base, html):
    page = tmp_path / 'pilot'
    page.mkdir(parents=True)
    (page / 'manifest.json').write_text(json.dumps({'url': base + '/'}))
    (page / 'snapshot.html').write_text(html)
    return page


def test_a_compressed_response_is_decoded_before_it_is_frozen(tmp_path, encoded_site):
    page = page_with(tmp_path, encoded_site, '<html><head><link rel="stylesheet" href="/gz.css">'
                     '<link rel="stylesheet" href="/zl.css"><link rel="stylesheet" href="/raw.css"></head>'
                     '<body><p>x</p></body></html>')
    assert freeze(page) == {'page': 'pilot', 'assets': 4, 'playwright_removed': 0}
    files = {p.read_bytes() for p in (page / 'assets').iterdir()}
    assert b'\x89PNG-gzipped' in files
    assert b'p { color: red }' in files and b'q { color: blue }' in files
    assert any(b.startswith(b'p { background: url("/snapshot/pilot/assets/') for b in files)


def test_an_unknown_encoding_stops_the_default_freeze_and_is_skipped_when_tolerant(tmp_path, encoded_site):
    html = '<html><head><link rel="stylesheet" href="/br.css"></head><body><p>x</p></body></html>'
    strict = page_with(tmp_path / 'strict', encoded_site, html)
    with pytest.raises(ValueError, match='Unsupported content encoding: br'):
        freeze(strict)
    tolerant = page_with(tmp_path / 'tolerant', encoded_site, html)
    assert freeze(tolerant, tolerant=True)['missing'] == 1
    assert '<link rel="stylesheet" href="data:text/css,">' in (tolerant / 'snapshot.html').read_text()


def test_a_bare_url_word_in_a_selector_is_not_a_url():
    seen = []
    def asset(value, base, css=False):
        seen.append(value)
        return '/local.png'
    css = 'input[type=url],input[type=text]{width:100%}.u{background:url(a.png)}'
    assert rewrite_css(css, 'https://origin.test/s.css', asset) == (
        'input[type=url],input[type=text]{width:100%}.u{background:url("/local.png")}')
    assert seen == ['a.png']


def test_a_url_left_open_at_the_end_of_a_style_attribute_is_read_to_the_end(tmp_path):
    page = page_with(tmp_path, 'https://origin.test', '<html><body><div class="card" style="background-image:'
                     'url(https://cdn.test/9fde27db/scale-to-width-down/500">Games</div></body></html>')
    seen = []
    def fetch(url):
        seen.append(url)
        return b'\x89PNG', url, 'image/png'
    freeze(page, fetch=fetch)
    assert seen == ['https://cdn.test/9fde27db/scale-to-width-down/500']
    sheets = [p.read_text() for p in (page / 'assets').iterdir() if p.suffix == '.css']
    assert len(sheets) == 1 and sheets[0].endswith('{background-image:url("/snapshot/pilot/assets/'
                                                   + next(p.name for p in (page / 'assets').iterdir()
                                                          if p.suffix == '.png') + '")}')
    # A url( that is open but not at the end, or holds a space, is still a capture for a person to review.
    with pytest.raises(ValueError, match='Unsupported CSS url'):
        rewrite_css('a{b:url(x y.png}', 'https://origin.test/', lambda *a, **k: '/l')


def test_a_real_font_or_image_with_an_unlisted_type_is_kept(tmp_path):
    files = {'https://use.typekit.test/a.woff2': (b'wOF2-font', 'application/font-woff2'),
             'https://use.typekit.test/b': (b'OTTO-font', 'font/opentype'),
             'https://use.typekit.test/c': (b'wOFF-font', 'application/x-font-woff'),
             'https://use.typekit.test/d': (b'\x00\x01\x00\x00ttf', 'font/truetype'),
             'https://cdn.test/get?name=Graphik.otf': (b'OTTO-graphik', 'application/octet-stream'),
             'https://cdn.test/menu.webp': (b'RIFF\x10\x00\x00\x00WEBPVP8 ', 'text/plain'),
             'https://cdn.test/hero.avif': (b'\x00\x00\x00\x1cftypavif', 'text/plain')}
    css = ''.join(f'@font-face{{font-family:f{i};src:url({url})}}' for i, url in enumerate(list(files)[:5]))
    page = page_with(tmp_path, 'https://origin.test', f'<html><head><style>{css}</style></head><body>'
                     '<img src="https://cdn.test/menu.webp"><img src="https://cdn.test/hero.avif"></body></html>')
    freeze(page, fetch=lambda url: (files[url][0], url, files[url][1]))
    kept = {p.read_bytes(): p.suffix for p in (page / 'assets').iterdir() if p.suffix != '.css'}
    assert kept == {b'wOF2-font': '.woff2', b'OTTO-font': '.otf', b'wOFF-font': '.woff',
                    b'\x00\x01\x00\x00ttf': '.ttf', b'OTTO-graphik': '.otf',
                    b'RIFF\x10\x00\x00\x00WEBPVP8 ': '.webp', b'\x00\x00\x00\x1cftypavif': '.avif'}


def test_an_empty_or_unknown_file_with_an_unlisted_type_is_still_refused(tmp_path):
    html = '<html><body><img src="https://bat.test/action/0?ti=1"></body></html>'
    pixel = lambda url: (b'', url, 'text/plain')
    with pytest.raises(ValueError, match='Unsupported asset content type: text/plain'):
        freeze(page_with(tmp_path / 'strict', 'https://origin.test', html), fetch=pixel)
    assert freeze(page_with(tmp_path / 'tolerant', 'https://origin.test', html), fetch=pixel,
                  tolerant=True)['missing'] == 1


def test_a_non_ascii_address_is_sent_percent_encoded(tmp_path, encoded_site):
    page = page_with(tmp_path, encoded_site, '<html><body><img src="/Screenshot\u202fPM.png" alt="Shot"></body></html>')
    assert freeze(page) == {'page': 'pilot', 'assets': 1, 'playwright_removed': 0}
    assert [p.read_bytes() for p in (page / 'assets').iterdir()] == [b'\x89PNG\r\n\x1a\nshot']


def test_dot_segments_in_an_absolute_address_are_resolved_as_a_browser_does(tmp_path):
    asked = []
    def fetch(url):
        asked.append(url)
        return b'<svg xmlns="http://www.w3.org/2000/svg"/>', url, 'image/svg+xml'
    css = ('a{background:url(https://cdn.test/latest/styles/../images/arrow.svg?v=2)}'
           'b{background:url(./x/./../images/close.svg)}')
    page = page_with(tmp_path, 'https://origin.test/site', f'<html><head><style>{css}</style></head><body>'
                     '<img src="https://cdn.test/a/./b/../c.svg"></body></html>')
    freeze(page, fetch=fetch)
    assert sorted(asked) == ['https://cdn.test/a/c.svg', 'https://cdn.test/latest/images/arrow.svg?v=2',
                             'https://origin.test/site/images/close.svg']
