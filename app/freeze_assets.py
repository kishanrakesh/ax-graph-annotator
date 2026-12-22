"""Freeze captured images, fonts and CSS BEFORE participant collection.

python app/freeze_assets.py data/google_page [data/other_page ...]
Downloads anonymously without browser cookies. Failed downloads leave the capture
untouched. Rebuild/check capture fingerprints and layout before launch.

python app/freeze_assets.py --tolerant data/google_page [...]
Tolerant mode (launch build, 22 Dec 2026): assets disappear from the sites over time. A file
that fails to download, has an unsupported content type or no http(s) address is skipped
instead of stopping the freeze: its reference becomes an empty data: URL, so the page loads
nothing for it and asks no other site, and the page's freeze_report.json lists it with the
error and what referenced it. Everything else is frozen exactly as in the default mode.

Both modes drop Playwright's inspector overlay (every element whose tag starts with x-pw-, with its
contents; left in the captures by page.pause()) and count it as "playwright_removed".
"""
import argparse
import gzip
import hashlib
import zlib
from html import escape
from pathlib import Path
import json
import re
import shutil
import string
import tempfile
from urllib.parse import urljoin, urlsplit, urldefrag, quote
from urllib.request import Request, urlopen

from snapshot_safety import InertHTML


def download(url):
    if not url.isascii():
        # Browsers send a non-ASCII address percent-encoded; urllib can't send it as it is (example.test's
        # screenshot names hold a narrow no-break space, 22 Dec 2026). ASCII addresses are sent unchanged.
        url = quote(url, safe=string.punctuation)
    with urlopen(Request(url, headers={'User-Agent': 'AX-Graph-asset-freeze/1'}), timeout=30) as response:
        data = decode_content(response.read(), response.headers.get('Content-Encoding'), url)
        return data, response.geturl(), response.headers.get_content_type()


def decode_content(data, encoding, url):
    """Undo a Content-Encoding the server applied unasked (no Accept-Encoding is sent): example.test serves its
    stylesheets gzipped regardless (22 Dec 2026), and the compressed bytes are not the file."""
    for coding in reversed([c.strip().lower() for c in (encoding or '').split(',') if c.strip()]):
        if coding in {'gzip', 'x-gzip'}:
            data = gzip.decompress(data)
        elif coding == 'deflate':
            try:
                data = zlib.decompress(data)
            except zlib.error:
                data = zlib.decompress(data, -zlib.MAX_WBITS)  # Raw deflate, which some servers send.
        elif coding != 'identity':
            raise ValueError('Unsupported content encoding: ' + coding + ' at ' + url)
    return data


REPORT = 'freeze_report.json'
# Tolerant mode: what a skipped file's reference becomes. Both load nothing and ask no site; the
# snapshot CSP admits data: for images, fonts and styles, so they log no violation either.
SKIPPED = {False: 'data:,', True: 'data:text/css,'}
# Elements with no end tag, so dropping one (inside the Playwright overlay) leaves nothing open.
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source',
        'track', 'wbr'}


def css_unescape(value):
    return re.sub(r'\\([0-9a-fA-F]{1,6}\s?|.)',
                  lambda m: chr(int(m[1].strip(), 16)) if re.fullmatch(r'[0-9a-fA-F]{1,6}\s?', m[1]) else m[1], value)


# CSS token boundaries: do not rewrite URL-looking text in comments or strings.
_TOKEN = re.compile(r'/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|'
                    r'@?(?:[-\w]|\\(?:[0-9a-fA-F]{1,6}\s?|.))+', re.S)
_URL = re.compile(r'\(\s*(?:"((?:\\.|[^"\\])*)"|\'((?:\\.|[^\'\\])*)\'|((?:\\.|[^)\\])*?))\s*\)', re.S)
# An unquoted url( left open at the end of the text: CSS reads it to the end (a url token may end at EOF), so
# browsers load it. example.test's markup has style="background-image:url(https://...500" (22 Dec 2026).
_URL_TO_END = re.compile(r'\(\s*((?:\\.|[^)\\"\'(\s])+)\s*\Z', re.S)


def rewrite_css(text, base, asset):
    parts, end, importing = [], 0, False
    for token in _TOKEN.finditer(text):
        if token.start() < end:
            continue
        raw = token.group()
        if raw.startswith('/*'):
            continue
        name = css_unescape(raw).lower()
        start, stop, value, is_css = token.start(), token.end(), None, False
        if importing and raw.startswith(('"', "'")):
            value, is_css = css_unescape(raw[1:-1]), True
        elif name == 'url' and text.startswith('(', stop):
            match = _URL.match(text, stop) or _URL_TO_END.match(text, stop)
            if not match:
                raise ValueError('Unsupported CSS url(); capture needs review.')
            value = css_unescape(next(v for v in match.groups() if v is not None).strip())
            stop, is_css = match.end(), importing
        elif name == '@import':
            importing = True
            continue
        else:
            importing = False
            continue
        if value is not None:
            replacement = asset(value, base, css=is_css)
            parts.extend((text[end:start], 'url("' + replacement.replace('"', '%22') + '")'))
            end, importing = stop, False
    parts.append(text[end:])
    return ''.join(parts)


# A file whose declared type is not listed above is kept when its first bytes say what it is, as browsers judge
# fonts and images. On the 35 study captures (22 Dec 2026) 226 real fonts came as application/font-woff2,
# font/opentype, application/x-font-woff, font/truetype or font/x-woff, and images with no Content-Type at all
# (which urllib reports as text/plain). Anything else, such as an empty tracking pixel, stays unsupported.
_MAGIC = ((b'\x89PNG\r\n\x1a\n', '.png'), (b'\xff\xd8\xff', '.jpg'), (b'GIF87a', '.gif'), (b'GIF89a', '.gif'),
          (b'wOF2', '.woff2'), (b'wOFF', '.woff'), (b'OTTO', '.otf'), (b'\x00\x01\x00\x00', '.ttf'),
          (b'true', '.ttf'), (b'\x00\x00\x01\x00', '.ico'))


def sniff(data):
    for magic, suffix in _MAGIC:
        if data.startswith(magic):
            return suffix
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    if data[4:8] == b'ftyp' and data[8:12] in (b'avif', b'avis'):
        return '.avif'
    if len(data) > 36 and data[34:36] == b'LP':
        return '.eot'
    head = data[:4096].lstrip().lower()
    if head.startswith((b'<svg', b'<?xml')) and b'<svg' in head:
        return '.svg'
    return None


class Freezer(InertHTML):
    def __init__(self, page, folder, base, fetch, tolerant=False):
        super().__init__()
        self.page, self.folder, self.base, self.fetch = page, folder, base, fetch
        self.urls, self.inline, self.style = {}, [], None
        self.style_attrs = {}
        # Tolerant mode: skipped files by URL (url, error, referenced_by), and what is asking for the
        # current file: an element and attribute such as "<img src>", or a stylesheet's URL.
        self.tolerant, self.missing, self.failed, self.referrer = tolerant, {}, set(), 'snapshot.html'
        # Playwright's inspector overlay: x-pw-* elements dropped so far, and the open tags of the one being dropped.
        self.playwright, self.dropping = 0, []

    def skip(self, url, css, error):
        entry = self.missing.setdefault(url, {'url': url, 'error': error, 'referenced_by': []})
        if self.referrer not in entry['referenced_by']:
            entry['referenced_by'].append(self.referrer)
        return SKIPPED[css]

    def save_css(self, text):
        filename = hashlib.sha256(text.encode()).hexdigest() + '.css'
        (self.folder / filename).write_text(text, encoding='utf-8')
        return self.local(filename)

    def local(self, filename):
        return '/snapshot/' + quote(self.page, safe='') + '/assets/' + filename

    def asset(self, value, base, css=False):
        if not value or value.startswith(('#', 'data:')):
            return value
        url, fragment = urldefrag(urljoin(base, value))
        path = urlsplit(url).path
        if '/./' in path + '/' or '/../' in path + '/':
            # Resolve "." and ".." in an absolute address as a browser does; urljoin leaves an absolute reference as
            # written, and example.test's CDN refused "styles/../images/" (403, 22 Dec 2026).
            url = urljoin(url, path + ('?' + urlsplit(url).query if urlsplit(url).query else ''))
        if urlsplit(url).scheme not in {'http', 'https'}:
            error = ValueError('Asset must use http(s) or data: ' + value[:120])
            if not self.tolerant:
                raise error
            return self.skip(url, css, f'{type(error).__name__}: {error}')
        key = (url, css)
        if key in self.failed:
            return self.skip(url, css, None)
        if key not in self.urls:
            # Allocate before recursion: cyclic @imports reference a stable local file.
            filename = hashlib.sha256((url + str(css)).encode()).hexdigest()
            self.urls[key] = filename + ('.css' if css else '.asset')
            try:
                data, final_url, mime = self.fetch(url)
                suffix = None if css or mime == 'text/css' else self.suffix(mime, url, final_url, data)
            except Exception as error:
                if not self.tolerant:
                    raise
                del self.urls[key]
                self.failed.add(key)
                return self.skip(url, css, f'{type(error).__name__}: {error}')
            if suffix is None:
                # CSS URLs resolved against the redirect target, never the original page.
                text = data.decode('utf-8-sig')
                outer, self.referrer = self.referrer, url
                try:
                    data = rewrite_css(text, final_url, self.asset).encode()
                finally:
                    self.referrer = outer
                filename += '.css'
            else:
                filename += suffix
            self.urls[key] = filename
            (self.folder / filename).write_bytes(data)
        return self.local(self.urls[key]) + ('#' + fragment if fragment else '')

    @staticmethod
    def suffix(mime, url, final_url, data=b''):
        suffix = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif',
            'image/svg+xml': '.svg', 'image/webp': '.webp', 'image/avif': '.avif',
            'font/woff2': '.woff2', 'font/woff': '.woff', 'font/ttf': '.ttf',
            'application/font-woff': '.woff', 'application/vnd.ms-fontobject': '.eot',
            'font/otf': '.otf', 'image/x-icon': '.ico'}.get(mime)
        if suffix is None and mime in {'application/octet-stream', 'binary/octet-stream', 'application/font-sfnt', 'application/x-font-ttf'}:
            candidate = Path(urlsplit(final_url).path).suffix.lower()
            if candidate in {'.woff2', '.woff', '.ttf', '.otf', '.eot', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.svg', '.ico'}:
                suffix = candidate
        if suffix is None:
            suffix = sniff(data)
        if suffix is None:
            raise ValueError('Unsupported asset content type: ' + mime + ' at ' + url)
        return suffix

    def srcset(self, value):
        # Read URL tokens before descriptors, as HTML does. Commas inside a
        # URL (including data URLs and image-service queries) are significant.
        candidates, offset = [], 0
        while offset < len(value):
            while offset < len(value) and (value[offset].isspace() or value[offset] == ','):
                offset += 1
            start = offset
            while offset < len(value) and not value[offset].isspace():
                offset += 1
            url = value[start:offset]
            if not url:
                break
            if url.endswith(','):
                candidates.append(self.candidate(url.rstrip(','), ''))
                continue
            start, depth = offset, 0
            while offset < len(value):
                char = value[offset]
                if char == ',' and depth == 0:
                    break
                if char == '(':
                    depth += 1
                elif char == ')':
                    depth -= 1
                offset += 1
            descriptor = value[start:offset].strip()
            candidates.append(self.candidate(url, descriptor))
            offset += 1
        return ', '.join(candidate for candidate in candidates if candidate is not None)

    def candidate(self, url, descriptor):
        local = self.asset(url, self.base)
        if local == SKIPPED[False] and not url.startswith('data:'):
            return None  # Tolerant mode: a missing candidate is left out, so the browser can't pick it.
        return local + (' ' + descriptor if descriptor else '')

    # Playwright's inspector overlay (<x-pw-glass>, left by page.pause() during capture; launch build, 22 Dec 2026)
    # belongs to no website: every element whose tag starts with x-pw- goes, with everything inside it, and is counted.
    def handle_starttag(self, tag, attrs):
        if self.dropping or tag.startswith('x-pw-'):
            self.playwright += tag.startswith('x-pw-')
            if tag not in VOID:
                self.dropping.append(tag)
            return
        super().handle_starttag(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        if self.dropping or tag.startswith('x-pw-'):
            self.playwright += tag.startswith('x-pw-')
            return
        super().handle_startendtag(tag, attrs)

    def handle_entityref(self, name):
        if not self.dropping:
            super().handle_entityref(name)

    def handle_charref(self, name):
        if not self.dropping:
            super().handle_charref(name)

    def handle_comment(self, data):
        if not self.dropping:
            super().handle_comment(data)

    def handle_decl(self, decl):
        if not self.dropping:
            super().handle_decl(decl)

    def _start(self, tag, attrs, closed):
        if self.noscript:
            return super()._start(tag, attrs, closed)
        values = dict(attrs)
        if tag == 'base' and values.get('href'):
            self.base = urljoin(self.base, values['href'])
        rewritten = []
        for name, value in attrs:
            if name in {'integrity', 'crossorigin', 'nonce'}:
                continue
            self.referrer = '<' + tag + ' ' + name + '>'
            if name == 'style' and value:
                marker = str(len(self.inline))
                # High selector specificity models inline declarations while
                # preserving !important precedence over normal declarations.
                selector = '[data-ax-frozen-style="' + marker + '"]' + ':not(' + ''.join('#ax-freeze-unused-' + str(i) for i in range(32)) + ')'
                self.inline.append(selector + '{' + rewrite_css(value, self.base, self.asset) + '}')
                rewritten.append(('data-ax-frozen-style', marker))
                continue
            if value:
                if tag == 'link' and name == 'href' and 'stylesheet' in (values.get('rel') or '').lower().split():
                    value = self.asset(value, self.base, css=True)
                elif name == 'src' and tag in {'img', 'source', 'input'}:
                    value = self.asset(value, self.base)
                elif name == 'poster' and tag == 'video':
                    value = self.asset(value, self.base)
                elif name in {'href', 'xlink:href'} and tag == 'image':
                    value = self.asset(value, self.base)
                elif name == 'srcset' and tag in {'img', 'source'}:
                    value = self.srcset(value)
            rewritten.append((name, value))
        if tag == 'style':
            # The CSS moves to a frozen file (a <link> after the end tag); the now-empty
            # <style> node stays so DOM positions don't shift. The snapshot CSP admits
            # exactly an empty inline style (snapshot_safety.EMPTY_STYLE_HASH).
            self.style, self.style_attrs = [], values
        super()._start(tag, rewritten, closed)

    def handle_data(self, data):
        if self.dropping:
            return
        if self.style is not None:
            self.style.append(data)
        else:
            super().handle_data(data)

    def handle_endtag(self, tag):
        if self.dropping:
            if tag in self.dropping:  # closes it and anything still open inside it, as the HTML parser does
                del self.dropping[len(self.dropping) - 1 - self.dropping[::-1].index(tag):]
            return
        if tag == 'style' and self.style is not None:
            self.referrer = '<style>'
            text = rewrite_css(''.join(self.style), self.base, self.asset)
            self.style = None
            super().handle_endtag(tag)
            media = self.style_attrs.get('media')
            self.parts.append('<link rel="stylesheet" href="' + self.save_css(text) + '"' +
                              (' media="' + escape(media, quote=True) + '"' if media else '') + '>')
            return
        if tag == 'html' and self.inline:
            self.parts.append('<link rel="stylesheet" href="' + self.save_css('\n'.join(self.inline)) + '">')
            self.inline.clear()
        super().handle_endtag(tag)


def freeze(page, fetch=download, tolerant=False):
    page = Path(page)
    if (page / 'assets').exists():
        raise ValueError('Assets already exist; freeze a fresh capture copy.')
    manifest = json.loads((page / 'manifest.json').read_text()) if (page / 'manifest.json').exists() else {}
    original = (page / 'snapshot.html').read_text(encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='.freeze-', dir=page) as scratch:
        assets = Path(scratch) / 'assets'; assets.mkdir()
        parser = Freezer(page.name, assets, manifest.get('url', ''), fetch, tolerant)
        parser.feed(original); parser.close()
        if parser.style is not None:
            raise ValueError('Unclosed style element; capture needs review.')
        if parser.inline:
            parser.parts.append('<link rel="stylesheet" href="' + parser.save_css('\n'.join(parser.inline)) + '">')
        frozen = ''.join(parser.parts)
        temporary = Path(scratch) / 'snapshot.html'
        temporary.write_text(frozen, encoding='utf-8')
        count = len(list(assets.iterdir()))
        result = {'page': page.name, 'assets': count, 'playwright_removed': parser.playwright}
        if tolerant:
            report = Path(scratch) / REPORT
            report.write_text(json.dumps({**result, 'missing': list(parser.missing.values())}, indent=1) + '\n',
                              encoding='utf-8')
            result['missing'] = len(parser.missing)
        shutil.move(str(assets), page / 'assets')
        try:
            if tolerant:
                report.replace(page / REPORT)
            temporary.replace(page / 'snapshot.html')
        except BaseException:
            shutil.rmtree(page / 'assets')
            if tolerant:
                (page / REPORT).unlink(missing_ok=True)
            raise
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pages', nargs='+', type=Path)
    parser.add_argument('--tolerant', action='store_true',
                        help='Skip a file that fails to download and list it in the page\'s ' + REPORT +
                             '; by default a missing file stops the freeze and leaves the page untouched.')
    args = parser.parse_args()
    for page in args.pages:
        print(json.dumps(freeze(page, tolerant=args.tolerant)))
