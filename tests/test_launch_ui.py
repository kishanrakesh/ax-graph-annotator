"""The tool's own screens after the UI and practice jury (20 Dec 2026), in a real browser.

The guided walk puts nothing over the page (no dark box, no help panel, no pop-up when it opens): its help, the
source, the progress and the save feedback are in one side panel, whose buttons share one style (app/ui.css), sit in
labelled groups and show a visible focus ring. A save says "Saving…" until the checklist is ready (Codex's save race:
the success pop-up used to show while Next still ignored clicks). Text and buttons keep at least 4.5:1 (the page list's
badge and button were 2.16:1 and 3.66:1). Withdrawal sits beside the study code, and the consent and code screens look
like the rest, with the code in a monospace block. Chromium runs fully intercepted, as in test_annotation_browser.py.
"""
import re

from test_annotation_browser import browser, page, open_walk, wait_target_count  # noqa: F401
from test_guided_walk import client, TARGET  # noqa: F401
from test_rehearsal_fixes import rendered_contrast

QUICK = 5000  # ms: what a shown state needs; the old screens fail here instead of waiting 30 s


def overlays(page):
    """Everything the annotator added to the captured page's body, with its text."""
    return page.frames[1].evaluate("""() => [...document.body.children]
        .filter(el => !['BUTTON', 'P', 'A'].includes(el.tagName))
        .map(el => ({cls: el.className, text: el.textContent.trim()}))""")


def test_the_guided_walk_puts_no_box_help_or_pop_up_over_the_page(page):  # noqa: F811
    page.goto("http://study.test/annotate/page1")
    # Read the page the moment the walk is ready, while a pop-up from opening it would still show (it lasts 3 s).
    added = page.wait_for_function("""() => {
        const frame = document.getElementById('snapshot-frame').contentDocument;
        if (document.getElementById('walk-position').textContent !== 'Source 1 of 2') return false;
        return [...frame.body.children].map(el => el.textContent.trim());
    }""").json_value()
    assert not [text for text in added if "Guided walk" in text or "Controls:" in text], "no dark box over the page"
    assert not [text for text in added if text.startswith("🎯")], "no pop-up when the walk opens"
    frame = page.frames[1]
    assert frame.locator(".ax-overlay-0").count() == 0, "no dark box over the page"
    assert frame.locator("#_closeHelp").count() == 0, "no help panel inside the page"
    # The top bar no longer repeats the help or counts annotations; the side panel has both.
    assert page.locator("#status").count() == 0
    assert "Press H" not in page.locator("#topbar").inner_text()


def test_help_sits_in_the_side_panel_and_h_shows_or_hides_it_from_the_page_or_the_panel(page):  # noqa: F811
    frame = open_walk(page)
    help_text, toggle = page.locator("#walk-instructions"), page.locator("#help-toggle")
    assert help_text.is_visible()
    assert (toggle.inner_text(), toggle.get_attribute("aria-expanded")) == ("Hide help", "true")
    toggle.click()
    assert help_text.is_hidden()
    assert (toggle.inner_text(), toggle.get_attribute("aria-expanded")) == ("Show help", "false")
    frame.locator("body").press("h")  # on the captured page
    page.wait_for_function("!document.getElementById('walk-instructions').hidden", timeout=QUICK)
    assert toggle.get_attribute("aria-expanded") == "true"
    toggle.focus()
    page.keyboard.press("h")  # in the side panel
    page.wait_for_function("document.getElementById('walk-instructions').hidden", timeout=QUICK)
    assert toggle.inner_text() == "Show help"


def test_the_side_panel_groups_its_buttons_in_one_style(page):  # noqa: F811
    open_walk(page)
    # Unfinished left the answers' group in design D (22 Dec 2026): it takes an answer back
    # (test_answer_buttons_browser.py).
    groups = {"Change source": ["Previous", "Next"],
              "Your answer for this source": ["Targets reviewed", "None", "Unsure"]}
    for name, buttons in groups.items():
        group = page.get_by_role("group", name=name)
        assert group.locator("button").all_inner_texts() == buttons
        assert all("ui-btn" in cls for cls in group.locator("button").evaluate_all("els => els.map(e => e.className)"))
    assert "ui-btn--primary" in page.locator("#walk-complete").get_attribute("class")
    assert "ui-btn--quiet" in page.locator("#help-toggle").get_attribute("class")
    # The current source, its saved count, progress and Complete page sit together under the controls; the help
    # follows them (it used to come between the controls and the source's name).
    order = ("#walk-controls", "#walk-source", "#walk-state", "#walk-progress", "#walk-complete", "#walk-instructions")
    tops = [page.locator(s).bounding_box()["y"] for s in order]
    assert tops == sorted(tops)


def test_a_save_says_saving_until_the_checklist_is_ready(page, client):  # noqa: F811
    frame = open_walk(page)
    assert page.locator("#walk-saving").count() == 1, "the side panel has a line for Saving…"
    assert page.locator("#walk-saving").inner_text() == ""
    held, holding = [], [True]

    def hold(route):  # the checklist's refresh after a save waits until the test lets it through
        if holding[0] and route.request.method == "GET":
            held.append(route)
        else:
            route.fallback()
    page.route(lambda url: "/api/walk/page1" in url, hold)

    frame.locator(f"xpath={TARGET}").click()
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the checklist refresh started"
    # The server has the pair; the checklist hasn't refreshed. This is the interval Codex found.
    assert len(client.get(f"/api/annotations/page1?code={client.code}").json) == 1
    assert page.locator("#walk-saving").inner_text() == "Saving…"
    assert page.locator("#walk-panel").get_attribute("aria-busy") == "true"
    assert not [o for o in overlays(page) if o["text"].startswith("✅")], "no success pop-up before the checklist"
    page.locator("#walk-next").click()  # ignored while saving, and the panel says why
    holding[0] = False
    held.pop().fallback()
    wait_target_count(page, 1)
    assert page.locator("#walk-saving").inner_text() == ""
    assert page.locator("#walk-panel").get_attribute("aria-busy") == "false"
    assert page.locator("#walk-position").inner_text() == "Source 1 of 2"
    assert [o for o in overlays(page) if o["text"].startswith("✅ Target:")], "the success pop-up once it's ready"

    # The walk's own changes say it too: an answer, until the checklist has it.
    holding[0] = True
    page.click('[data-state="targets"]')
    for _ in range(100):
        if held:
            break
        page.wait_for_timeout(50)
    assert held, "the checklist refresh started"
    assert page.locator("#walk-saving").inner_text() == "Saving…"
    holding[0] = False
    held.pop().fallback()
    page.wait_for_function("document.getElementById('walk-message').textContent === 'Review saved.'", timeout=QUICK)
    assert page.locator("#walk-saving").inner_text() == ""


def test_text_and_controls_keep_at_least_4_5_to_1(page, client):  # noqa: F811
    # The page list: the study code, Switch code, the zero badge, the green badge and the start button.
    page.goto("http://study.test/")
    page.locator("#snapshots .snapshot-card").first.wait_for()
    for selector in (".user-info", ".annotation-count.zero", ".btn-annotate", "#tutorial-intro"):
        assert rendered_contrast(page, selector) >= 4.5, selector
    # The annotation screen: the top bar on the gradient, and the side panel's buttons in each style and state.
    open_walk(page)
    for selector in ("#annotator-info", "#back-to-list", "#walk-next", "#walk-previous", '[data-state="none"]',
                     "#walk-complete", "#help-toggle", "#walk-position", "#walk-checklist li:nth-child(1) button",
                     "#walk-checklist li:nth-child(2) button"):
        assert rendered_contrast(page, selector) >= 4.5, selector
    page.frames[1].locator(f"xpath={TARGET}").click()  # one saved part, for the green badge
    wait_target_count(page, 1)
    page.goto("http://study.test/")
    page.locator("#snapshots .annotation-count:not(.zero)").first.wait_for()
    assert rendered_contrast(page, "#snapshots .annotation-count") >= 4.5


def focus_ring(locator):
    return locator.evaluate("""el => { const s = getComputedStyle(el);
        return [document.activeElement === el, s.outlineStyle, s.outlineWidth, s.outlineColor]; }""")


def test_keyboard_focus_shows_the_same_ring_on_every_control(page):  # noqa: F811
    ring = ["solid", "3px", "rgb(30, 27, 75)"]
    open_walk(page)
    page.locator("#walk-position").click()
    page.keyboard.press("Tab")  # Previous is disabled on the first source, so Tab goes to Next
    assert focus_ring(page.locator("#walk-next")) == [True, *ring]
    page.keyboard.press("Tab")  # Targets reviewed is disabled with no saved target (design D), so Tab goes to None
    assert focus_ring(page.locator('[data-state="none"]')) == [True, *ring]
    page.locator("#snapshot-zoom").focus()
    page.keyboard.press("Tab")
    assert focus_ring(page.locator("#back-to-list")) == [True, *ring]
    page.goto("http://study.test/")
    page.locator("#snapshots .snapshot-card").first.wait_for()
    page.locator("#displayName").click()
    page.keyboard.press("Tab")
    assert focus_ring(page.get_by_role("button", name="Switch code")) == [True, *ring]


def test_withdrawal_sits_beside_the_study_code_on_the_page_list(page):  # noqa: F811
    page.goto("http://study.test/")
    page.locator("#mainContent").wait_for(state="visible")
    link = page.locator('a[href="/withdraw"]')
    assert link.count() == 1
    assert page.locator('.user-info a[href="/withdraw"]').count() == 1, "in the study code's box"
    code, near = page.locator("#displayName").bounding_box(), link.bounding_box()
    assert abs((near["y"] + near["height"] / 2) - (code["y"] + code["height"] / 2)) < 20, "on the code's line"
    assert near["y"] < page.locator("#tutorial").bounding_box()["y"], "above the tutorial and the page list"


def test_the_consent_and_code_screens_look_like_the_rest_with_the_code_in_a_monospace_block(page):  # noqa: F811
    page.goto("http://study.test/consent")
    assert page.locator("body").get_attribute("class") == "ui-screen"
    assert page.locator("main").get_attribute("class") == "ui-card"
    agree, decline = page.get_by_role("button", name="I agree"), page.get_by_role("button", name="I don't agree")
    assert "ui-btn--primary" in agree.get_attribute("class")
    assert "ui-btn--secondary" in decline.get_attribute("class")
    for selector in ("main h1", 'button[value="agree"]', 'button[type="button"]'):
        assert rendered_contrast(page, selector) >= 4.5, selector
    agree.click()
    page.wait_for_url("http://study.test/api/code")
    assert page.locator("body").get_attribute("class") == "ui-screen"
    code = page.locator("#code")
    assert re.fullmatch(r"[A-Z0-9]{4}-[A-Z0-9]{4}", code.inner_text())
    assert code.evaluate("el => getComputedStyle(el).fontFamily").endswith("monospace")
    assert code.evaluate("el => getComputedStyle(el).display") == "inline-block"
    assert rendered_contrast(page, "#code") >= 4.5
    done = page.get_by_role("button", name="I've written it down")
    assert "ui-btn--primary" in done.get_attribute("class")
    assert rendered_contrast(page, "main button") >= 4.5
