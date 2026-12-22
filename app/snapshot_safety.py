"""Render an inert snapshot without deleting nodes and shifting graph XPaths.

Sandbox/CSP enforce script isolation. Removing navigation attributes also stops
ordinary links and refresh before the trusted parent's click handlers attach.
<noscript> keeps its element but loses its content: captures ran with scripts on,
so the fallback was never shown, and without scripts it would render (and can hide the page).
"""
import base64
import hashlib
from html import escape
from html.parser import HTMLParser


# The freeze step moves each <style> block's CSS into a local file but keeps the empty
# <style> node, so no XPath shifts. This hash (of the empty string) admits exactly that
# empty element: no inline CSS can apply, and the page logs no CSP violation.
EMPTY_STYLE_HASH = "'sha256-" + base64.b64encode(hashlib.sha256(b'').digest()).decode() + "'"
CSP = "; ".join((
    "sandbox allow-same-origin", "default-src 'none'", "script-src 'none'",
    "script-src-attr 'none'", "connect-src 'none'", "object-src 'none'",
    "frame-src 'none'", "base-uri 'none'", "form-action 'none'",
    "frame-ancestors 'self'", "style-src 'self' data: " + EMPTY_STYLE_HASH,
    "img-src 'self' data:", "font-src 'self' data:",
))


class InertHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = []
        self.noscript = 0

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs, False)
        if tag == "noscript":
            self.noscript += 1

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, True)

    def _start(self, tag, attrs, closed):
        if self.noscript:
            return
        values = dict(attrs)
        safe = []
        for name, value in attrs:
            if name.startswith("on") or name in {
                "action", "formaction", "target", "formtarget", "srcdoc", "ping", "download",
                "http-equiv", "autofocus", "nonce",
            }:
                continue
            if name in {"href", "xlink:href"}:
                stylesheet = tag == "link" and "stylesheet" in (values.get("rel") or "").lower().split()
                symbol = tag == "use" and (value or "").startswith("#")
                image = tag == "image"
                if not (stylesheet or symbol or image):
                    continue
            if tag in {"script", "iframe", "frame", "object", "embed", "applet"} and name in {
                "src", "data", "code", "codebase", "archive", "type", "sandbox",
            }:
                continue
            # SVG animation must not restore a stripped link/action later.
            if tag in {"animate", "animatemotion", "animatetransform", "set", "discard"} and name in {
                "attributename", "to", "from", "by", "values",
            }:
                continue
            safe.append((name, value))
        if tag == "script":
            safe.append(("type", "application/x-ax-graph-inert"))
        if tag in {"iframe", "frame"}:
            safe.append(("sandbox", ""))
        text = "".join(" " + name + ("" if value is None else '="' + escape(value, quote=True) + '"')
                       for name, value in safe)
        self.parts.append("<" + tag + text + ("/>" if closed else ">"))

    def handle_endtag(self, tag):
        if tag == "noscript" and self.noscript:
            self.noscript -= 1
        if not self.noscript:
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.noscript:
            self.parts.append(data)

    def handle_entityref(self, name):
        if not self.noscript:
            self.parts.append(f"&{name};")

    def handle_charref(self, name):
        if not self.noscript:
            self.parts.append(f"&#{name};")

    def handle_comment(self, data):
        if not self.noscript:
            self.parts.append(f"<!--{data}-->")

    def handle_decl(self, decl):
        if not self.noscript:
            self.parts.append(f"<!{decl}>")


def inert_html(html):
    parser = InertHTML()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)
