import json
import sys
from pathlib import Path

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import web_annotator as wa
import annotation_store as store
from consent_helpers import issue
from test_prelaunch import participant
from test_guided_walk import write_page, walk, review, complete, save_pair

NOTICE = ("The optional review opens after the page's other annotators finish. While the study is open, "
          "you can come back with your study code to see whether it is available. We will not send a notification.")


def get_review(c, page='page1'):
    return c.get(f'/api/optional-review/{page}?code={c.code}')


def finish(c, selected=False):
    if selected:
        assert save_pair(c).status_code == 201
    assert review(c, state='targets' if selected else 'none').status_code == 200
    assert review(c, 'later', 'unsure').status_code == 200
    assert complete(c).status_code == 200


def trio(c):
    people = [c]
    for _ in range(2):
        other = wa.app.test_client()
        other.code = issue(other).json['code']
        people.append(other)
    for person in people:
        walk(person)  # Start before the page fills.
    finish(people[0])
    finish(people[1], selected=True)
    finish(people[2])
    return people


def test_return_notice_and_review_shell_verbatim(participant):
    finish(participant)
    assert walk(participant).json.get('return_notice') == NOTICE
    shell = participant.get('/annotate/page1').text
    assert 'id="return-notice"' in shell and 'id="optional-review-link"' in shell
    shell = participant.get('/optional-review/page1').text
    assert 'Optional review' in shell
    assert 'You may skip this review.' in shell
    assert 'Look at the two marked parts of the saved page. Does part B help explain part A?' in shell
    for word in ('Yes', 'No', 'Unsure', 'Leave review'):
        assert f'>{word}<' in shell


def test_review_gated_to_three_counted_codes_and_never_practice(participant):
    c = participant
    assert get_review(c).status_code == 409
    outsider = wa.app.test_client()
    outsider.code = issue(outsider).json['code']
    trio(c)
    assert get_review(c).status_code == 200
    assert get_review(outsider).status_code == 403
    assert c.get('/api/optional-review/page1').status_code == 403
    write_page(wa.DATA_DIR / 'practice_1')
    assert get_review(c, 'practice_1').status_code == 404
    assert c.get('/optional-review/practice_1').status_code == 404
    assert c.get('/api/walk/practice_1?code=' + c.code).json.get('review_available') is False


def test_saved_blind_draw_answers_exports_and_withdrawal(participant, tmp_path):
    from export_annotations import export as team_export
    from export_public_annotations import export as public_export
    c = participant
    people = trio(c)
    before = wa.load_annotations('page1')
    response = get_review(c)
    assert response.status_code == 200
    body = response.json
    assert 0 < len(body['pairs']) <= 30
    assert get_review(c).json == body
    assert all(set(p) == {'source_id', 'target_id', 'source_xpath', 'target_xpath', 'answer'} for p in body['pairs'])
    assert any(p['source_id'] == 'source' and p['target_id'] == 'target' for p in body['pairs'])
    pair = body['pairs'][0]
    def answer(**extra):
        return c.post('/api/optional-review/page1', json={'code': c.code, 'pair_index': 0,
            'answer': 'yes', 'graph_sha256': body['graph_sha256'],
            'snapshot_sha256': body['snapshot_sha256'], **extra})
    assert answer(answer='bogus').status_code == 422
    assert answer(pair_index=100).status_code == 422
    assert answer(graph_sha256='old').status_code == 409
    assert answer(code=people[1].code).status_code == 409  # No saved draw for that code yet.
    assert answer().status_code == 200
    assert get_review(c).json['pairs'][0]['answer'] == 'yes'
    assert wa.load_annotations('page1') == before
    assert set(wa.completed_codes('page1')) == {p.code for p in people}
    team_export(wa.DATA_DIR, tmp_path / 'team')
    exported = json.loads((tmp_path / 'team/page1/optional_reviews.json').read_text())
    assert exported[c.code][0] == {'source_id': pair['source_id'], 'target_id': pair['target_id'], 'answer': 'yes'}
    public = public_export(wa.DATA_DIR, tmp_path / 'public.json')
    reviewed = next(r for r in public if r.get('optional_review'))
    assert reviewed['optional_review'] == exported[c.code]
    raw = (tmp_path / 'public.json').read_text()
    assert all(p.code not in raw for p in people) and 'sha256' not in raw and '2026-' not in raw
    backup = (wa.DATA_DIR / 'annotations.sqlite3').read_bytes()
    assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200
    for restore in (False, True):
        if restore:
            (wa.DATA_DIR / 'annotations.sqlite3').write_bytes(backup)
            from reapply_withdrawals import reapply
            reapply(wa.DATA_DIR, [{'withdrawals': [c.code], 'enrollment_total': 3}])
        with store.transaction(wa.DATA_DIR) as db:
            for table in ('optional_review_draws', 'optional_review_answers'):
                assert not db.execute(f'SELECT * FROM {table} WHERE code = ?', (c.code,)).fetchall()


def test_review_draw_maximum_mixture_determinism_and_own_only_exclusion(participant):
    # Expand a real synthetic capture before annotating; many more than 30 possible pairs.
    path = wa.DATA_DIR / 'page1/page.graph.json'
    graph = json.loads(path.read_text())
    html = wa.DATA_DIR / 'page1/snapshot.html'
    for i in range(50):
        node = dict(graph['nodes'][2], id=f't{i}', xpath=f'/html[1]/body[1]/p[{i+2}]', text=f'Text {i}')
        graph['nodes'].append(node)
    path.write_text(json.dumps(graph))
    html.write_text(html.read_text().replace('</body>', ''.join(f'<p>Text {i}</p>' for i in range(50)) + '</body>'))
    people = trio(participant)
    # Add synthetic current pairs without changing completed walks.
    with store.transaction(wa.DATA_DIR) as db:
        base = store.load_annotations(db, 'page1')[0]
        extra = []
        for i in range(20):
            extra.append({**base, 'graph_mapping': {'source_id': 'source', 'target_id': f't{i}'}})
        extra.append({**base, 'annotator': people[0].code, 'graph_mapping': {'source_id': 'source', 'target_id': 't49'}})
        store.replace_annotations(db, 'page1', [base, *extra])
        # Keep the first participant a valid target completer after adding own pair.
        record = store.load_walks(db, 'page1')[people[0].code]
        record['states']['source'] = 'targets'
        store.replace_walks(db, 'page1', {people[0].code: record})
    body = get_review(participant).json
    assert len(body['pairs']) == 30
    chosen = {('source', 'target')} | {('source', f't{i}') for i in range(20)}
    edges = [(p['source_id'], p['target_id']) for p in body['pairs']]
    assert len(set(edges)) == 30
    assert len(set(edges) & chosen) == 15
    assert ('source', 't49') not in edges
    assert get_review(participant).json == body
    with store.transaction(wa.DATA_DIR) as db:
        db.execute('DELETE FROM optional_review_draws WHERE code = ?', (participant.code,))
    assert get_review(participant).json == body  # Same seed reconstructs the same draw.


def test_review_closes_on_edit_and_recapture(participant):
    trio(participant)
    # An edit made before the review is opened takes the completion back, and the review with it.
    assert review(participant, state='unfinished').status_code == 200
    assert get_review(participant).status_code == 409
    finish(participant)
    assert get_review(participant).status_code == 200
    # Once the review has shown its pairs, the first pass is final (20 Dec 2026; tests/test_first_pass_lock.py).
    assert review(participant, state='unfinished').status_code == 409
    assert get_review(participant).status_code == 200
    path = wa.DATA_DIR / 'page1/snapshot.html'
    path.write_text(path.read_text() + '\n')
    assert get_review(participant).status_code == 409
