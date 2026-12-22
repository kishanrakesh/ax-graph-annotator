"""Tolerant freezing (launch build, 22 Dec 2026). Assets disappear from the sites over time, so the default strict
freeze, which stops at the first missing file, can no longer freeze a capture whose page lost one thumbnail. The
opt-in tolerant mode skips a file that fails to download, lists it in the page's freeze report (URL, error, what
referenced it) and otherwise freezes exactly as the strict mode does. A skipped reference loads nothing and asks no
other site for anything."""
import json
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "app"))
from freeze_assets import freeze  # noqa: E402

PAGE = '''<html><head><link rel="stylesheet" href="/site.css"><style>.b { background: url(/gone-bg.png) }</style></head>
<body><img src="/gone.png" alt="Gone"><img src="/logo.png" alt="Logo">
<picture><source srcset="/gone-2x.png 2x, /logo.png 1x"><img src="/logo.png" alt=""></picture>
<div style="background-image:url('/gone-inline.png')">Text</div><button>Go</button><p>Label</p></body></html>'''

PRESENT = {
    'https://origin.test/site.css': (b'@import "/gone.css"; @font-face{font-family:x;src:url(/gone.woff2)} '
                                     b'.a{background:url(/logo.png)}', 'text/css'),
    'https://origin.test/logo.png': (b'logo', 'image/png'),
}
GONE = ['https://origin.test/gone.png', 'https://origin.test/gone-bg.png', 'https://origin.test/gone-2x.png',
        'https://origin.test/gone-inline.png', 'https://origin.test/gone.css', 'https://origin.test/gone.woff2']


def make_page(parent, html=PAGE):
    page = parent / 'pilot'
    page.mkdir(parents=True)
    (page / 'manifest.json').write_text(json.dumps({'url': 'https://origin.test/'}))
    (page / 'snapshot.html').write_text(html)
    return page


def site(resources, seen):
    def fetch(url):
        seen.append(url)
        if url not in resources:
            raise HTTPError(url, 404, 'Not Found', {}, None)
        data, mime = resources[url]
        return data, url, mime
    return fetch


def test_default_freeze_still_stops_at_the_first_missing_file(tmp_path):
    page = make_page(tmp_path)
    with pytest.raises(HTTPError):
        freeze(page, fetch=site(PRESENT, []))
    assert (page / 'snapshot.html').read_text() == PAGE
    assert not (page / 'assets').exists() and not (page / 'freeze_report.json').exists()


def test_tolerant_freeze_skips_each_missing_file_and_reports_it(tmp_path):
    page, seen = make_page(tmp_path), []
    result = freeze(page, fetch=site(PRESENT, seen), tolerant=True)
    report = json.loads((page / 'freeze_report.json').read_text())
    missing = {entry['url']: entry for entry in report['missing']}
    # site.css, logo.png and the two generated sheets (the <style> element's CSS, the style attributes' CSS).
    assert result == {'page': 'pilot', 'assets': 4, 'playwright_removed': 0, 'missing': 6}
    assert sorted(missing) == sorted(GONE)
    assert all(entry['error'] == 'HTTPError: HTTP Error 404: Not Found' for entry in missing.values())
    assert {url: entry['referenced_by'] for url, entry in missing.items()} == {
        'https://origin.test/gone.png': ['<img src>'],
        'https://origin.test/gone-bg.png': ['<style>'],
        'https://origin.test/gone-2x.png': ['<source srcset>'],
        'https://origin.test/gone-inline.png': ['<div style>'],
        'https://origin.test/gone.css': ['https://origin.test/site.css'],
        'https://origin.test/gone.woff2': ['https://origin.test/site.css'],
    }
    assert len(seen) == len(set(seen)), 'each file is asked for once'
    frozen = (page / 'snapshot.html').read_text()
    # A skipped file loads nothing and asks no other site: no original address is left anywhere.
    assert 'origin.test' not in frozen
    for path in (page / 'assets').iterdir():
        assert b'origin.test' not in path.read_bytes()
    assert '<img src="data:," alt="Gone">' in frozen
    # A missing srcset candidate is left out, so the browser can't pick it over the one that works.
    logo = next(path.name for path in (page / 'assets').iterdir() if path.read_bytes() == b'logo')
    assert f'<source srcset="/snapshot/pilot/assets/{logo} 1x">' in frozen
    # Every element is still there, in order: the graph's XPaths still point at the same nodes.
    assert frozen.count('<img') == 3 and '<button>Go</button><p>Label</p>' in frozen


def test_tolerant_freeze_skips_unusable_files_and_addresses_too(tmp_path):
    html = ('<html><body><img src="/soft-404.png"><img src="blob:https://origin.test/1234">'
            '<img src="/ok.png"></body></html>')
    page, seen = make_page(tmp_path, html), []
    resources = {'https://origin.test/soft-404.png': (b'<html>gone</html>', 'text/html'),
                 'https://origin.test/ok.png': (b'ok', 'image/png')}
    result = freeze(page, fetch=site(resources, seen), tolerant=True)
    missing = {e['url']: e['error'] for e in json.loads((page / 'freeze_report.json').read_text())['missing']}
    assert missing == {
        'https://origin.test/soft-404.png': 'ValueError: Unsupported asset content type: text/html at '
                                            'https://origin.test/soft-404.png',
        'blob:https://origin.test/1234': 'ValueError: Asset must use http(s) or data: blob:https://origin.test/1234',
    }
    assert result['missing'] == 2 and result['assets'] == 1
    assert (page / 'snapshot.html').read_text().count('src="data:,"') == 2


def test_tolerant_freeze_with_nothing_missing_matches_the_default(tmp_path):
    everything = {**PRESENT, **{url: (b'css{}' if url.endswith('.css') else b'x',
                                      'text/css' if url.endswith('.css') else
                                      'font/woff2' if url.endswith('.woff2') else 'image/png') for url in GONE}}
    strict, tolerant = make_page(tmp_path / 'strict'), make_page(tmp_path / 'tolerant')
    default = freeze(strict, fetch=site(everything, []))
    assert default == {'page': 'pilot', 'assets': 10, 'playwright_removed': 0}
    assert freeze(tolerant, fetch=site(everything, []), tolerant=True) == {**default, 'missing': 0}
    assert (tolerant / 'snapshot.html').read_bytes() == (strict / 'snapshot.html').read_bytes()
    files = lambda page: {p.name: p.read_bytes() for p in (page / 'assets').iterdir()}
    assert files(tolerant) == files(strict)
    assert json.loads((tolerant / 'freeze_report.json').read_text()) == {'page': 'pilot', 'assets': 10,
                                                                          'playwright_removed': 0, 'missing': []}
    assert not (strict / 'freeze_report.json').exists()


def test_tolerant_flag_on_the_command_line(tmp_path):
    page = make_page(tmp_path, '<html><head><style>p { color: red }</style></head><body><p>x</p></body></html>')
    out = subprocess.run([sys.executable, str(REPO / 'app' / 'freeze_assets.py'), '--tolerant', str(page)],
                         capture_output=True, text=True, cwd=REPO)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == {'page': 'pilot', 'assets': 1, 'playwright_removed': 0, 'missing': 0}
    assert json.loads((page / 'freeze_report.json').read_text())['missing'] == []
