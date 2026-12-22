from test_annotation_browser import browser, page, client
from test_launch_review import trio, NOTICE
import web_annotator as wa


def test_optional_review_browser_notice_markers_answers_and_reload(page, client):
    trio(client)
    before = wa.load_annotations('page1')
    page.goto('http://study.test/annotate/page1')
    page.locator('#return-notice').wait_for(state='visible')
    assert page.locator('#return-notice').inner_text() == NOTICE
    page.locator('#optional-review-link').click()
    page.locator('#mark-a').wait_for(state='visible')
    page.locator('#mark-b').wait_for(state='visible')
    assert page.get_by_role('heading', name='Optional review').is_visible()
    assert page.locator('#review-answers button').all_inner_texts() == ['Yes', 'No', 'Unsure']
    gaps = page.evaluate("""() => { const b = [...document.querySelectorAll('#review-answers button')].map(e => e.getBoundingClientRect()); return [b[1].left - b[0].right, b[2].left - b[1].right]; }""")
    assert min(gaps) >= 4, gaps
    first = page.locator('#mark-a').bounding_box()
    page.select_option('#snapshot-zoom', '1.5')
    assert page.locator('#mark-a').bounding_box()['width'] > first['width']
    page.get_by_role('button', name='Yes', exact=True).click()
    page.wait_for_function("document.getElementById('review-message').textContent === 'Review saved.'")
    saved = client.get('/api/optional-review/page1?code=' + client.code).json
    assert saved['pairs'][0]['answer'] == 'yes'
    page.reload()
    page.locator('#mark-a').wait_for(state='visible')
    assert client.get('/api/optional-review/page1?code=' + client.code).json == saved
    assert wa.load_annotations('page1') == before
    page.get_by_role('link', name='Leave review').click()
    assert '/annotate/page1' in page.url
