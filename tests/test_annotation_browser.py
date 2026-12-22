"""Real Chromium checks, fully intercepted locally. Launch failures are UNVERIFIED.

No socket server or network requests are needed: every study.test URL is served
by the Flask test client, and every other URL is blocked by Playwright.
"""
import json
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright, Error as PlaywrightError

from test_guided_walk import client, SOURCE, TARGET
import web_annotator as wa


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        try:
            instance = pw.chromium.launch(headless=True)
        except PlaywrightError as error:
            pytest.skip(f"UNVERIFIED: Chromium cannot launch here: {str(error).splitlines()[0]}")
        yield instance
        instance.close()


@pytest.fixture
def page(browser, client):
    with browser.new_context(viewport={"width": 1366, "height": 900}) as context:
        context.add_init_script(f"localStorage.setItem('study_code', {json.dumps(client.code)})")
        def serve(route):
            request = route.request
            parsed = urlsplit(request.url)
            if parsed.netloc != "study.test":
                route.abort()
                return
            response = client.open(parsed.path + ("?" + parsed.query if parsed.query else ""),
                                   method=request.method, data=request.post_data,
                                   headers={"Content-Type": request.headers.get("content-type", "")})
            route.fulfill(status=response.status_code, body=response.data,
                          headers={k: v for k, v in response.headers.items()
                                   if k.lower() not in {"content-length", "transfer-encoding"}})
        context.route("**/*", serve)
        tab = context.new_page()
        yield tab


def test_c15_browser_viewport_and_highlight_after_resize_zoom_scroll(page):
    page.goto("http://study.test/annotate/page1")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 1 of 2'")
    frame = page.frames[1]
    assert frame.evaluate("[innerWidth, innerHeight]") == [1366, 900]
    width = frame.locator(f"xpath={SOURCE}").evaluate("el => el.getBoundingClientRect().width")
    page.set_viewport_size({"width": 1000, "height": 700})
    assert frame.evaluate("[innerWidth, innerHeight]") == [1366, 900]
    page.select_option("#snapshot-zoom", "1.5")
    assert frame.evaluate("[innerWidth, innerHeight]") == [1366, 900]
    assert width > 0
    # Compare logical iframe coordinates, which scale together in the parent.
    assert frame.evaluate("""() => {
        document.body.style.minHeight = '2500px';
        window.scrollTo(0, 50);
        return true;
    }""")
    # Poll in the trusted parent: the snapshot sandbox blocks its own rAF
    # callbacks, including wait_for_function retries after the first check.
    page.wait_for_function("""({xpath, width}) => {
        const snapshot = document.getElementById('snapshot-frame').contentWindow;
        const doc = snapshot.document;
        const source = doc.evaluate(xpath, doc, null, XPathResult.FIRST_ORDERED_NODE_TYPE,
                                    null).singleNodeValue.getBoundingClientRect();
        const box = doc.querySelector('._annotHighlight').getBoundingClientRect();
        return snapshot.scrollY === 50 && Math.abs(source.width - width) < 1 &&
            ['top', 'left', 'width', 'height'].every(key => Math.abs(source[key] - box[key]) < 1);
    }""", arg={"xpath": SOURCE, "width": width})


def test_c16_browser_snapshot_cannot_run_or_navigate_and_walk_still_saves(page, client):
    from test_snapshot_safety import HOSTILE
    (wa.DATA_DIR / "page1" / "snapshot.html").write_text(HOSTILE)
    page.goto("http://study.test/annotate/page1")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 1 of 2'")
    assert page.evaluate("window.snapshotRan") is None
    frame = page.frames[1]
    frame.locator("a").first.click()
    wait_target_count(page, 1)
    # A plain link click now saves a target. Remove it before the label check.
    page.wait_for_timeout(450)
    frame.locator("a").first.click()
    wait_target_count(page, 0)
    frame.locator("form").evaluate("form => form.requestSubmit()")
    assert frame.url.startswith("http://study.test/snapshot/page1/view")
    assert page.url == "http://study.test/annotate/page1"
    assert page.evaluate("window.snapshotRan") is None
    # The annotator's help panel also contains paragraphs. Select the graph's
    # target, keeping strict locator matching rather than accepting any <p>.
    frame.locator(f"xpath={TARGET}").click()
    wait_target_count(page, 1)
    page.wait_for_function("""() => Array.from(
        document.getElementById('snapshot-frame').contentDocument.querySelectorAll('._annotHighlight')
    ).some(box => box.style.borderColor === 'limegreen')""")
    saved = client.get(f"/api/annotations/page1?code={client.code}").json
    assert len(saved) == 1
    assert (saved[0]["graph_mapping"]["source_id"], saved[0]["graph_mapping"]["target_id"]) == ("source", "target")
    assert page.locator("#walk-state").inner_text() == "unfinished; 1 saved targets"
    assert page.locator("#walk-position").inner_text() == "Source 1 of 2"
    assert page.locator("#walk-next").is_enabled()
    page.click('[data-state="targets"]')
    page.wait_for_function("document.getElementById('walk-progress').textContent === '1 of 2 reviewed'")
    # An answer never moves the walk; Next does.
    page.wait_for_function("document.getElementById('walk-message').textContent === 'Review saved.'")
    assert page.locator("#walk-position").inner_text() == "Source 1 of 2"
    assert page.locator("#walk-state").inner_text() == "targets; 1 saved targets"
    assert page.locator("#walk-next").is_enabled()
    page.click("#walk-next")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 2 of 2'")
    assert page.locator("#walk-state").inner_text() == "unfinished; 0 saved targets"
    assert page.locator("#walk-previous").is_enabled()
    assert page.locator("#walk-next").is_disabled()
    page.click("#walk-previous")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 1 of 2'")
    page.click("#walk-next")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 2 of 2'")
    page.click('[data-state="none"]')
    page.wait_for_function("document.getElementById('walk-progress').textContent === '2 of 2 reviewed'")
    page.click("#walk-complete")
    page.wait_for_function("document.getElementById('walk-message').textContent.includes('completed and counted')")
    page.reload()
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 2 of 2'")
    assert page.locator("#walk-complete").is_disabled()


def test_walk_controls_stay_put_when_a_source_name_wraps(page):
    # Fast review clicks Next repeatedly: a long name above the buttons pushed them down.
    graph_path = wa.DATA_DIR / "page1" / "page.graph.json"
    graph = json.loads(graph_path.read_text())
    next(n for n in graph["nodes"] if n["id"] == "later")["text"] = "A long name that wraps " * 8
    graph_path.write_text(json.dumps(graph))
    page.goto("http://study.test/annotate/page1")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 1 of 2'")
    controls = ["#walk-previous", "#walk-next", '[data-state="targets"]', '[data-state="unfinished"]']
    before = [page.locator(c).bounding_box() for c in controls]
    page.click("#walk-next")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 2 of 2'")
    assert page.locator("#walk-source").bounding_box()["height"] > 60
    assert [page.locator(c).bounding_box() for c in controls] == before


def test_noscript_fallback_does_not_hide_the_captured_page(page):
    # Captures ran with scripts on, so <noscript> content was never shown; the inert view
    # runs without scripts, and Google's fallback hid every div, span and p (26 Oct).
    (wa.DATA_DIR / "page1" / "snapshot.html").write_text(
        '<html><body><noscript><style>button,p,a{display:none}</style>'
        '<div>JavaScript is not available.</div></noscript>'
        '<button>Go</button><p>Label</p><a href="/away">Later</a></body></html>')
    page.goto("http://study.test/annotate/page1")
    page.wait_for_function("document.getElementById('walk-position').textContent === 'Source 1 of 2'")
    frame = page.frames[1]
    assert "JavaScript is not available" not in frame.locator("body").inner_text()
    assert frame.locator(f"xpath={SOURCE}").is_visible()
    assert frame.locator(f"xpath={TARGET}").is_visible()
    assert frame.locator("noscript").count() == 1  # kept, so no XPath shifts


def open_walk(page):
    page.goto("http://study.test/annotate/page1")
    wait_target_count(page, 0)
    return page.frames[1]


def wait_target_count(page, count):
    page.wait_for_function("""count => {
        const frame = document.getElementById('snapshot-frame').contentWindow;
        return document.getElementById('walk-state').textContent === `unfinished; ${count} saved targets`
            && !frame.annotationBusy && !frame.walkBusy;
    }""", arg=count)


def test_walk_plain_click_saves_and_second_click_removes_persistently(page, client):
    frame = open_walk(page)
    frame.locator(f"xpath={TARGET}").click()
    wait_target_count(page, 1)
    saved = client.get(f"/api/annotations/page1?code={client.code}").json
    assert len(saved) == 1 and saved[0]["graph_mapping"]["target_id"] == "target"
    assert frame.locator('._annotHighlight').evaluate_all(
        "boxes => boxes.some(box => box.style.borderColor === 'limegreen')")
    # Reload also proves that a saved target remains clickable for removal.
    page.reload()
    wait_target_count(page, 1)
    frame = page.frames[1]
    assert frame.locator('._annotHighlight').evaluate_all(
        "boxes => boxes.some(box => box.style.borderColor === 'limegreen')")
    frame.locator(f"xpath={TARGET}").click()
    wait_target_count(page, 0)
    assert client.get(f"/api/annotations/page1?code={client.code}").json == []
    assert not frame.locator('._annotHighlight').evaluate_all(
        "boxes => boxes.some(box => box.style.borderColor === 'limegreen')")
    page.reload()
    wait_target_count(page, 0)


@pytest.mark.parametrize("modifier", ["Control", "Meta", "Shift"])
def test_walk_modifier_click_is_a_target_and_never_changes_source(page, client, modifier):
    frame = open_walk(page)
    # Click another source widget: old Ctrl-click jumped the walk to it.
    frame.locator("a").first.click(modifiers=[modifier])
    wait_target_count(page, 1)
    assert page.locator("#walk-position").inner_text() == "Source 1 of 2"
    saved = client.get(f"/api/annotations/page1?code={client.code}").json
    assert [(a["graph_mapping"]["source_id"], a["graph_mapping"]["target_id"])
            for a in saved] == [("source", "later")]


def test_walk_double_click_keeps_target_saved(page, client):
    frame = open_walk(page)
    frame.locator(f"xpath={TARGET}").dblclick(delay=50)
    wait_target_count(page, 1)
    # Give a potentially queued second mutation time to finish.
    page.wait_for_timeout(450)
    wait_target_count(page, 1)
    assert len(client.get(f"/api/annotations/page1?code={client.code}").json) == 1
    frame.locator(f"xpath={TARGET}").click()
    wait_target_count(page, 0)


def test_walk_link_and_submit_button_clicks_stay_inert(page, client):
    path = wa.DATA_DIR / "page1" / "snapshot.html"
    path.write_text(path.read_text().replace('</body>',
        '<form action="/submitted"><button type="submit">Submit</button></form></body>'))
    frame = open_walk(page)
    original_url = frame.url
    frame.locator("a").first.click()
    wait_target_count(page, 1)
    frame.locator('form button').click()
    frame.locator('form').evaluate('form => form.requestSubmit()')
    page.wait_for_timeout(100)
    assert frame.url == original_url
    assert page.url == "http://study.test/annotate/page1"
    assert len(page.context.pages) == 1
    assert len(client.get(f"/api/annotations/page1?code={client.code}").json) == 1


def test_frozen_styles_and_trusted_overlay_work_under_local_only_csp(page):
    from freeze_assets import freeze
    capture = wa.DATA_DIR / 'page1'
    (capture / 'snapshot.html').write_text('<html><head><style>button { width: 240px; }</style></head>'
        '<body style="color: rgb(1, 2, 3)"><button>Go</button><p>Label</p><a>Later</a></body></html>')
    freeze(capture)
    violations = []
    page.on('console', lambda message: violations.append(message.text)
            if 'Content Security Policy' in message.text or 'Content-Security-Policy' in message.text else None)
    frame = open_walk(page)
    assert frame.locator('button').first.evaluate('el => getComputedStyle(el).width') == '240px'
    assert frame.locator('body').evaluate('el => getComputedStyle(el).color') == 'rgb(1, 2, 3)'
    # The trusted overlay stylesheet loads under the CSP. Its probe used to be the box over the page (.ax-overlay-0),
    # which the guided walk no longer shows (20 Dec 2026); the sheet's own rules are the probe now.
    page.wait_for_function("""[...document.getElementById('snapshot-frame').contentDocument.styleSheets]
        .some(sheet => (sheet.href || '').endsWith('/static/annotation_overlay.css') && sheet.cssRules.length > 0)""")
    assert frame.evaluate("""() => getComputedStyle(Object.assign(document.body.appendChild(document.createElement('div')),
        { className: 'ax-overlay-0' })).color""") == 'rgb(76, 175, 80)'
    frame.locator(f'xpath={TARGET}').click()
    wait_target_count(page, 1)
    assert not violations
