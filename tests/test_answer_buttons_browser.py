"""Design D for the answer buttons (Kishan, 22 Dec 2026 11:07, from Codex's answer-buttons audit, section 4), in a
real browser. The three answers keep their approved names, and an answer the server would refuse is greyed out:
with no saved part, "None" and "Unsure" are available and "Targets reviewed" is not; with one or more, only
"Targets reviewed". Availability follows the server's saved count after loading, moving, saving and removing.
"Unfinished" sits apart, with "Take back this element's answer. Your saved parts stay.", and at the last element the
panel says how many earlier elements still need an answer. "Complete page" keeps its rule.
These are Codex's four checks, which fail on the screen as it was (d0af3a6)."""
from test_annotation_browser import browser, page, open_walk, wait_target_count  # noqa: F401
from test_guided_walk import client, TARGET  # noqa: F401
from test_rehearsal_fixes import three_sources

UNDO_TEXT = "Take back this element's answer. Your saved parts stay."


def available(page):
    return {state: page.locator(f'[data-state="{state}"]').is_enabled() for state in ("targets", "none", "unsure")}


def at(page, text, count):
    page.wait_for_function("""([t, count]) => document.getElementById('walk-position').textContent === t
        && document.getElementById('walk-state').textContent.endsWith(`; ${count} saved targets`)
        && !document.getElementById('snapshot-frame').contentWindow.walkBusy""", arg=[text, count])


def test_check_1_an_untouched_element_offers_only_none_and_unsure(page):  # noqa: F811
    open_walk(page)
    assert available(page) == {"targets": False, "none": True, "unsure": True}
    assert page.locator('[data-state="unfinished"]').is_enabled()


def test_check_2_availability_follows_the_saved_count_both_ways_and_after_reload(page):  # noqa: F811
    frame = open_walk(page)
    frame.locator(f"xpath={TARGET}").click()
    wait_target_count(page, 1)
    assert available(page) == {"targets": True, "none": False, "unsure": False}
    page.click("#walk-next")
    at(page, "Source 2 of 2", 0)
    assert available(page) == {"targets": False, "none": True, "unsure": True}
    page.click("#walk-previous")
    at(page, "Source 1 of 2", 1)
    assert available(page) == {"targets": True, "none": False, "unsure": False}
    page.reload()
    wait_target_count(page, 1)
    assert available(page) == {"targets": True, "none": False, "unsure": False}
    page.frames[1].locator(f"xpath={TARGET}").click()  # Remove the only part.
    wait_target_count(page, 0)
    assert available(page) == {"targets": False, "none": True, "unsure": True}


def test_check_3_the_last_element_names_the_answers_still_missing(page):  # noqa: F811
    open_walk(page)
    remaining = page.locator("#walk-remaining")
    assert remaining.is_hidden()
    page.click("#walk-next")
    at(page, "Source 2 of 2", 0)
    assert remaining.inner_text() == "1 element still needs an answer. Use the checklist to return to it."
    page.click('[data-state="none"]')
    page.wait_for_function("document.getElementById('walk-message').textContent === 'Review saved.'")
    assert remaining.inner_text() == "1 element still needs an answer. Use the checklist to return to it."
    assert page.locator("#walk-checklist button").first.inner_text().endswith("— unfinished")
    assert page.locator("#walk-complete").is_disabled()
    page.locator("#walk-checklist button").first.click()  # The checklist goes back to it.
    at(page, "Source 1 of 2", 0)
    assert remaining.is_hidden()
    page.click('[data-state="unsure"]')
    page.wait_for_function("document.getElementById('walk-progress').textContent === '2 of 2 reviewed'")
    assert page.locator("#walk-complete").is_enabled()
    page.click("#walk-next")
    at(page, "Source 2 of 2", 0)
    assert remaining.is_hidden()


def test_check_3_counts_two_missing_answers_in_the_plural(page):  # noqa: F811
    three_sources()
    page.goto("http://study.test/annotate/page1")
    at(page, "Source 1 of 3", 0)
    page.click("#walk-next")
    at(page, "Source 2 of 3", 0)
    assert page.locator("#walk-remaining").is_hidden()  # Not the last element yet.
    page.click("#walk-next")
    at(page, "Source 3 of 3", 0)
    assert page.locator("#walk-remaining").inner_text() == (
        "2 elements still need an answer. Use the checklist to return to them.")


def test_check_4_unfinished_takes_back_an_answer_and_keeps_the_part(page, client):  # noqa: F811
    frame = open_walk(page)
    undo = page.locator('[data-state="unfinished"]')
    assert page.locator('#walk-decisions [data-state="unfinished"]').count() == 0, "not a fourth answer"
    assert page.get_by_role("group", name="Your answer for this source").locator("button").all_inner_texts() == [
        "Targets reviewed", "None", "Unsure"]
    assert undo.inner_text() == "Unfinished"
    assert page.locator("#walk-undo").inner_text().replace("\n", " ").endswith(UNDO_TEXT)
    assert "ui-btn--quiet" in undo.get_attribute("class")
    frame.locator(f"xpath={TARGET}").click()
    wait_target_count(page, 1)
    page.click('[data-state="targets"]')
    page.wait_for_function("document.getElementById('walk-state').textContent === 'targets; 1 saved targets'")
    undo.click()
    page.wait_for_function("document.getElementById('walk-state').textContent === 'unfinished; 1 saved targets'")
    assert page.locator("#walk-message").inner_text() == "Review saved."
    assert len(client.get(f"/api/annotations/page1?code={client.code}").json) == 1, "the part stays saved"
    assert client.get(f"/api/walk/page1?code={client.code}").json["sources"][0]["state"] == "unfinished"
    assert available(page) == {"targets": True, "none": False, "unsure": False}
