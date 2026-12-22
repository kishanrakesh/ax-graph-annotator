"""Fixes from the 14 Dec launch rehearsal. One rule: an answer never moves you;
Previous, Next and the checklist do."""
import json

from playwright.sync_api import TimeoutError as PlaywrightTimeout

from test_annotation_browser import browser, page, client
import web_annotator as wa


def position(page, text):
    page.wait_for_function("t => document.getElementById('walk-position').textContent === t", arg=text)


def answer(page, state, reviewed):
    page.click(f'[data-state="{state}"]')
    page.wait_for_function("""t => document.getElementById('walk-progress').textContent === t
        && document.getElementById('walk-message').textContent === 'Review saved.'""", arg=reviewed)


def three_sources():
    """page1 with a third visible source, so a jump would skip an element."""
    folder = wa.DATA_DIR / "page1"
    (folder / "snapshot.html").write_text(
        '<html><body><button>Go</button><p>Label</p><a href="/away">Later</a>'
        '<button>Third</button></body></html>')
    graph = json.loads((folder / "page.graph.json").read_text())
    third = next(n for n in graph["nodes"] if n["id"] == "hidden")
    third.update(text="Third", bin={"is_visible": 1})
    third["num"]["y_norm"] = .95
    (folder / "page.graph.json").write_text(json.dumps(graph))


def test_answer_keeps_the_walk_on_the_answered_source_fresh_and_resumed(page, client):
    three_sources()
    page.goto("http://study.test/annotate/page1")
    position(page, "Source 1 of 3")
    # Fresh page: no cursor saved yet. The answer must not move the walk.
    answer(page, "none", "1 of 3 reviewed")
    assert page.locator("#walk-position").inner_text() == "Source 1 of 3"
    assert page.locator("#walk-next").is_enabled()
    page.click("#walk-next")
    position(page, "Source 2 of 3")

    # Resumed page whose record has no cursor (saved before this fix): it opens at
    # the first unfinished source, and answering that one must not skip ahead.
    walks = wa.load_walks("page1")
    walks[client.code].pop("current_source", None)
    wa.save_walks("page1", walks)
    page.reload()
    position(page, "Source 2 of 3")
    answer(page, "unsure", "2 of 3 reviewed")
    assert page.locator("#walk-position").inner_text() == "Source 2 of 3"
    page.click("#walk-next")
    position(page, "Source 3 of 3")
    answer(page, "none", "3 of 3 reviewed")
    assert page.locator("#walk-position").inner_text() == "Source 3 of 3"
    # A reload returns to the element just answered.
    page.reload()
    position(page, "Source 3 of 3")


# Where the two marks sit inside the visible part of the saved page.
MARKS_IN_VIEW = """() => {
    const stage = document.getElementById('snapshot-stage').getBoundingClientRect();
    const frame = document.getElementById('snapshot-frame').getBoundingClientRect();
    const top = Math.max(stage.top, frame.top), bottom = Math.min(stage.bottom, frame.bottom);
    const left = Math.max(stage.left, frame.left), right = Math.min(stage.right, frame.right);
    const [a, b] = ['mark-a', 'mark-b'].map(id => document.getElementById(id));
    if (a.hidden || b.hidden) return null;
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    const inside = r => r.top >= top - 1 && r.bottom <= bottom + 1 && r.left >= left - 1 && r.right <= right + 1;
    return {a: inside(ra), b: inside(rb), a_top: (ra.top - top) / (bottom - top),
            span: Math.max(ra.bottom, rb.bottom) - Math.min(ra.top, rb.top), height: bottom - top,
            position: document.getElementById('review-position').textContent,
            page_end: (() => { const w = document.getElementById('snapshot-frame').contentWindow;
                return w.scrollY + w.innerHeight >= w.document.documentElement.scrollHeight - 1; })()};
}"""


def long_page():
    """page1 with its parts about 5,000 px down a tall page, some pairs far apart."""
    (wa.DATA_DIR / "page1" / "snapshot.html").write_text(
        '<html><body>' + '<br>' * 300 + '<button>Go</button><p>Label</p>' + '<br>' * 300
        + '<a href="/away">Later</a></body></html>')


def check_pair_in_view(page):
    try:
        page.wait_for_function(f"(() => {{ const v = ({MARKS_IN_VIEW})(); return v && v.a; }})", timeout=5000)
    except PlaywrightTimeout:
        pass  # Report what is on screen instead of a bare timeout.
    seen = page.evaluate(MARKS_IN_VIEW)
    assert seen and seen["a"], seen  # Part A is on screen.
    if seen["span"] <= .8 * seen["height"]:
        assert seen["b"], seen  # Both marked parts fit, so both are on screen.
    else:
        # They can't both fit: A near the top, B below, unless A is too near the page's end.
        assert seen["a_top"] < .34 or seen["page_end"], seen
    return seen


def test_optional_review_scrolls_each_pair_into_view_on_a_long_page(page, client):
    from test_launch_review import trio
    long_page()
    trio(client)
    page.goto("http://study.test/optional-review/page1")
    page.wait_for_function("document.getElementById('review-position').textContent.startsWith('Pair 1 of')")
    total = int(page.locator("#review-position").inner_text().split(" of ")[1])
    assert total >= 3
    seen = [check_pair_in_view(page)]
    assert page.frames[1].evaluate("scrollY") > 4000  # The pair sat far down; the page moved to it.
    for index in range(2, total + 1):
        page.click("#review-next")
        page.wait_for_function("t => document.getElementById('review-position').textContent === t",
                               arg=f"Pair {index} of {total}")
        seen.append(check_pair_in_view(page))
    page.click("#review-previous")
    page.wait_for_function("t => document.getElementById('review-position').textContent === t",
                           arg=f"Pair {total - 1} of {total}")
    check_pair_in_view(page)
    # Exercised: a pair that fits, and one too tall to fit with A placed near the top.
    assert any(s["span"] <= .8 * s["height"] for s in seen), seen
    assert any(s["span"] > s["height"] and s["a_top"] < .34 for s in seen), seen
    page.reload()
    page.wait_for_function("document.getElementById('review-position').textContent.startsWith('Pair 1 of')")
    check_pair_in_view(page)


def test_optional_review_answer_stays_on_the_pair_and_next_never_skips(page, client):
    from test_launch_review import trio
    trio(client)
    page.goto("http://study.test/optional-review/page1")
    page.wait_for_function("document.getElementById('review-position').textContent.startsWith('Pair 1 of')")
    total = int(page.locator("#review-position").inner_text().split(" of ")[1])
    assert total >= 3
    for index, answer in ((1, "Yes"), (2, "No")):
        page.get_by_role("button", name=answer, exact=True).click()
        page.wait_for_function("document.getElementById('review-message').textContent === 'Review saved.'")
        assert page.locator("#review-position").inner_text() == f"Pair {index} of {total}"
        assert page.get_by_role("button", name=answer, exact=True).get_attribute("aria-pressed") == "true"
        page.click("#review-next")
        page.wait_for_function("t => document.getElementById('review-position').textContent === t",
                               arg=f"Pair {index + 1} of {total}")
    saved = client.get("/api/optional-review/page1?code=" + client.code).json["pairs"]
    assert [p["answer"] for p in saved[:2]] == ["yes", "no"]  # No pair skipped.


# IRB-approved questionnaire (IRB-27-137), Step 8. Withdrawal, verbatim.
STEP8_ENTER = "Enter your study code to delete your study records."
STEP8_CONFIRM = ("This deletes your records from the study database. "
                 "It cannot remove data already published in anonymous form.")
STEP8_BUTTONS = ["Delete my records", "Cancel"]
STEP8_DONE = "Your records have been deleted."
# Navigation around the approved text: the page heading (the link's own words),
# the button that leads to the confirmation step, and the way back.
FRAME = ["Withdraw by code", "Back to page list"]


def screen(page):
    text = page.locator("main").inner_text()
    return [line.strip() for line in text.splitlines() if line.strip()]


def visible_buttons(page):
    return [b.inner_text() for b in page.locator("main button").all() if b.is_visible()]


def test_withdrawal_screens_match_questionnaire_step_8(page, client):
    page.goto("http://study.test/withdraw")
    assert screen(page) == [FRAME[0], STEP8_ENTER, "Continue", FRAME[1]]
    assert page.locator("main input").count() == 1  # Only the code: no name or email.
    assert page.get_by_label(STEP8_ENTER).is_visible()
    page.get_by_label(STEP8_ENTER).fill(client.code)
    page.get_by_role("button", name="Continue").click()
    assert screen(page) == [FRAME[0], STEP8_CONFIRM, " ".join(STEP8_BUTTONS), FRAME[1]]
    assert visible_buttons(page) == STEP8_BUTTONS
    # Cancel deletes nothing and returns to the code field.
    page.get_by_role("button", name="Cancel").click()
    assert screen(page) == [FRAME[0], STEP8_ENTER, "Continue", FRAME[1]]
    assert client.post("/api/code/check", json={"code": client.code}).json["ok"]
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("button", name="Delete my records").click()
    page.wait_for_function("t => document.getElementById('result').textContent === t", arg=STEP8_DONE)
    assert screen(page) == [FRAME[0], STEP8_DONE, FRAME[1]]
    assert not client.post("/api/code/check", json={"code": client.code}).json["ok"]


def test_withdrawal_unknown_code_returns_to_the_code_field(page, client):
    page.goto("http://study.test/withdraw")
    page.get_by_label(STEP8_ENTER).fill("ZZZZ-ZZZZ")
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("button", name="Delete my records").click()
    page.wait_for_function("document.getElementById('result').textContent !== ''")
    assert page.get_by_label(STEP8_ENTER).is_visible()
    assert page.locator("#result").inner_text() != STEP8_DONE
    assert client.post("/api/code/check", json={"code": client.code}).json["ok"]


def rendered_contrast(page, selector):
    """WCAG contrast between the darkest and lightest pixels the link actually shows."""
    import io
    from PIL import Image
    image = Image.open(io.BytesIO(page.locator(selector).screenshot())).convert("RGB")
    def luminance(rgb):
        c = [v / 255 for v in rgb]
        c = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in c]
        return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]
    values = sorted(luminance(p) for p in image.getdata())
    return (values[-1] + .05) / (values[0] + .05)


def withdraw_link_on_top(page):
    return page.evaluate("""() => {
        const link = document.querySelector('a[href="/withdraw"]'), r = link.getBoundingClientRect();
        return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === link;
    }""")


def test_withdraw_link_is_readable_and_clickable_on_the_first_screen(page, client):
    page.add_init_script("localStorage.removeItem('study_code')")
    page.goto("http://study.test/")
    assert page.locator("#loginModal, .modal").first.is_visible()  # The first-visit screen.
    assert rendered_contrast(page, 'a[href="/withdraw"]') >= 4.5
    assert withdraw_link_on_top(page)  # Not dimmed or blocked by the welcome overlay.
    page.locator('a[href="/withdraw"]').click()
    page.wait_for_url("http://study.test/withdraw")


def test_withdraw_link_is_readable_on_the_page_list(page, client):
    page.goto("http://study.test/")
    page.locator("#mainContent").wait_for(state="visible")
    assert rendered_contrast(page, 'a[href="/withdraw"]') >= 4.5
    assert withdraw_link_on_top(page)


def opened_by(page_id):
    with wa.database() as db:
        return {row[0] for row in db.execute('SELECT code FROM page_times WHERE snapshot = ?', (page_id,))}


def test_refused_optional_review_records_no_page_visit(page, client):
    from consent_helpers import issue
    from test_launch_review import trio
    annotator = wa.app.test_client()
    annotator.code = issue(annotator).json["code"]
    trio(annotator)  # The page's three counted annotators; the browser's code is not one.
    assert client.code not in opened_by("page1")
    page.goto("http://study.test/optional-review/page1")
    page.wait_for_function("document.getElementById('review-message').textContent"
                           " === 'This review is available only to this page\\'s three counted annotators.'")
    page.wait_for_load_state("networkidle")
    assert client.code not in opened_by("page1")
