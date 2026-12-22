import json
import re
import sqlite3
from pathlib import Path

import pytest
from test_guided_walk import write_page
import web_annotator as wa
import annotation_store as store


@pytest.fixture
def participant(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    write_page(data / 'page1')
    monkeypatch.setattr(wa, 'DATA_DIR', data)
    monkeypatch.delenv('DATABASE_URL', raising=False)
    c = wa.app.test_client()
    from flask import g
    with wa.app.app_context(), store.transaction(data) as db:
        g.annotation_db = db
        c.code = wa.issue_code()
    return c


def test_stage1_consent_required_and_decline_stores_nothing(participant):
    c = participant
    before = wa._load_codes()
    assert c.post('/api/code').status_code == 403
    page = c.get('/consent')
    assert page.status_code == 200
    assert 'LOCAL DEVELOPMENT DEMO' in page.text
    assert 'I agree' in page.text and "I don&#39;t agree" in page.text
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    assert c.post('/api/code', json={'token': token, 'decision': 'decline'}).status_code == 403
    assert wa._load_codes() == before
    assert 'Set-Cookie' not in page.headers


def test_stage1_agree_issues_once_with_consent(participant):
    c = participant
    page = c.get('/consent')
    assert page.status_code == 200
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    assert c.post('/api/code', json={'token': 'fake', 'decision': 'agree'}).status_code == 403
    response = c.post('/api/code', json={'token': token, 'decision': 'agree'})
    assert response.status_code == 201
    record = wa._load_codes()[response.json['code']]
    assert set(record) == {'issued_at', 'consented'} and record['consented'] is True
    assert c.post('/api/code', json={'token': token, 'decision': 'agree'}).status_code == 403


def test_stage2_withdrawal_survives_restore_and_blocks_code(participant, tmp_path):
    c = participant
    from test_guided_walk import save_pair, review, complete
    assert save_pair(c).status_code == 201
    assert review(c, state='targets').status_code == 200
    assert review(c, 'later', 'none').status_code == 200
    assert complete(c).status_code == 200
    original = (wa.DATA_DIR / 'annotations.sqlite3').read_bytes()
    assert c.get('/withdraw').status_code == 200
    assert c.post('/api/withdraw', json={'code': c.code}).status_code == 422
    assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200
    with store.transaction(wa.DATA_DIR) as db:
        assert not db.execute('SELECT * FROM codes WHERE code = ?', (c.code,)).fetchall()
        assert not store.load_annotations(db, 'page1', c.code)
        assert not db.execute('SELECT * FROM walks WHERE code = ?', (c.code,)).fetchall()
        assert not db.execute('SELECT * FROM completions WHERE code = ?', (c.code,)).fetchall()
    # Preserve the validated shutdown state in memory before restoring old bytes.
    with store.transaction(wa.DATA_DIR) as db:
        state = {'withdrawals': sorted(store.withdrawn_codes(db)),
                 'enrollment_total': db.execute('SELECT total FROM enrollment_count').fetchone()[0]}
    (wa.DATA_DIR / 'annotations.sqlite3').write_bytes(original)
    from reapply_withdrawals import reapply
    assert reapply(wa.DATA_DIR, [state]) == 1
    assert not c.post('/api/code/check', json={'code': c.code}).json['ok']
    assert c.get('/api/annotations/page1?code=' + c.code).status_code == 403
    from reapply_withdrawals import reapply
    assert reapply(wa.DATA_DIR) == 1
    with store.transaction(wa.DATA_DIR) as db:
        assert not db.execute('SELECT * FROM codes').fetchall()
        assert not db.execute('SELECT * FROM annotations').fetchall()
        assert not db.execute('SELECT * FROM walks').fetchall()
        assert not db.execute('SELECT * FROM completions').fetchall()
    # The union is durable in the restored database; repeated replay is harmless.
    assert reapply(wa.DATA_DIR) == 1
    assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200


def test_stage2_purge_failure_never_reports_success_or_deletes(participant, monkeypatch):
    original = wa.purge
    def broken(db, codes):
        original(db, codes)
        raise OSError('purge unavailable')
    monkeypatch.setattr(wa, 'purge', broken)
    assert participant.post('/api/withdraw', json={'code': participant.code, 'confirm': True}).status_code == 503
    assert participant.code in wa._load_codes()
    with store.transaction(wa.DATA_DIR) as db:
        assert not store.withdrawn_codes(db)


def test_stage3_first_open_and_first_completion_survive_edits(participant):
    c = participant
    from test_guided_walk import walk, review, complete
    assert c.get('/snapshot/page1/view?code=' + c.code).status_code == 200
    with store.transaction(wa.DATA_DIR) as db:
        opened, finished = db.execute('SELECT first_opened_at, first_completed_at FROM page_times WHERE code = ?', (c.code,)).fetchone()
    assert opened and finished is None
    assert walk(c).status_code == 200
    assert review(c).status_code == 200
    assert review(c, 'later', 'unsure').status_code == 200
    assert complete(c).status_code == 200
    with store.transaction(wa.DATA_DIR) as db:
        first = tuple(db.execute('SELECT first_opened_at, first_completed_at FROM page_times WHERE code = ?', (c.code,)).fetchone())
    assert first[0] == opened and first[1] >= opened
    assert review(c, state='unfinished').status_code == 200
    assert review(c, state='none').status_code == 200
    assert complete(c).status_code == 200
    with store.transaction(wa.DATA_DIR) as db:
        assert tuple(db.execute('SELECT first_opened_at, first_completed_at FROM page_times WHERE code = ?', (c.code,)).fetchone()) == first
    assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200
    with store.transaction(wa.DATA_DIR) as db:
        assert not db.execute('SELECT * FROM page_times').fetchall()


def test_stage4_public_export_allowlist_durations_and_unlinked_numbers(participant, tmp_path):
    from export_public_annotations import export
    c = participant
    from test_guided_walk import walk, save_pair, review, complete
    assert save_pair(c).status_code == 201
    assert review(c, state='targets').status_code == 200
    assert review(c, 'later', 'none').status_code == 200
    assert complete(c).status_code == 200
    write_page(wa.DATA_DIR / 'page2')
    graph_path = wa.DATA_DIR / 'page2' / 'page.graph.json'
    graph = json.loads(graph_path.read_text())
    for index, node in enumerate(graph['nodes']):
        node['id'] = index + 1
    graph_path.write_text(json.dumps(graph))
    body = c.get('/api/walk/page2?code=' + c.code).json
    assert c.post('/api/walk/page2', json={'code': c.code, 'source_id': 2, 'state': 'none',
        'graph_sha256': body['graph_sha256'], 'snapshot_sha256': body['snapshot_sha256']}).status_code == 200
    # Deliberately include arbitrary private keys: output must be allowlisted.
    with store.transaction(wa.DATA_DIR) as db:
        db.execute('UPDATE page_times SET first_opened_at = ?, first_completed_at = ? WHERE snapshot = ?',
                   ('2026-01-01T00:00:00+00:00', '2026-01-01T00:00:07+00:00', 'page1'))
        db.execute('UPDATE codes SET record = ?', (json.dumps({'issued_at': 'secret-clock', 'private': 'secret-private'}),))
    out = tmp_path / 'release.json'
    records = export(wa.DATA_DIR, out)
    assert records == json.loads(out.read_text())
    assert len(records) == 2
    assert {r['participant'] for r in records} == {1}
    first = next(r for r in records if r['page'] == 'page1')
    assert first['duration_seconds'] == 7
    assert first['annotations'] == [{'source_id': 'source', 'target_id': 'target'}]
    assert {a['state'] for a in first['answers']} == {'targets', 'none'}
    second = next(r for r in records if r['page'] == 'page2')
    assert second['duration_seconds'] is None
    assert second['answers'] == [{'source_id': 2, 'state': 'none'}]
    for r in records:
        assert set(r) == {'participant', 'page', 'annotations', 'answers', 'duration_seconds'}
    raw = out.read_text()
    for private in (c.code, '2026-', 'issued_at', 'completed_at', 'current_source', 'created_at', 'secret', 'mapping'):
        assert private not in raw
    assert list(tmp_path.glob('release*')) == [out]
    with pytest.raises(FileExistsError):
        export(wa.DATA_DIR, out)
    # Even a restored record with a ledger tombstone cannot enter release output.
    with store.transaction(wa.DATA_DIR) as db:
        db.execute('INSERT INTO withdrawals VALUES (?)', (c.code,))
    assert export(wa.DATA_DIR, tmp_path / 'after.json') == []


def test_stage5_practice_stays_open_and_out_of_coverage_and_exports(participant, tmp_path):
    c = participant
    from flask import g
    from test_guided_walk import review, complete
    # Populate study page, then copy synthetic captures and their complete walks.
    assert review(c).status_code == 200
    assert review(c, 'later', 'none').status_code == 200
    assert complete(c).status_code == 200
    import shutil
    for name in ('practice_10', 'practice_2', 'practice_1'):
        shutil.copytree(wa.DATA_DIR / 'page1', wa.DATA_DIR / name)
        with store.transaction(wa.DATA_DIR) as db:
            record = store.load_walks(db, 'page1')[c.code]
            for code in ('AAAA-AAAA', 'BBBB-BBBB', 'CCCC-CCCC'):
                db.execute('INSERT INTO codes VALUES (?, ?) ON CONFLICT(code) DO NOTHING', (code, '{}'))
                store.replace_walks(db, name, {code: record})
                db.execute('INSERT INTO completions(snapshot, code) VALUES (?, ?)', (name, code))
    assert not wa.page_is_full('practice_1')
    listing = c.get('/api/snapshots?code=' + c.code).json
    assert [p['id'] for p in listing][:3] == ['practice_1', 'practice_2', 'practice_10']
    body = c.get('/api/walk/practice_1?code=' + c.code).json
    assert body['practice'] is True
    for source in ('source', 'later'):
        assert c.post('/api/walk/practice_1', json={'code': c.code, 'source_id': source, 'state': 'none',
            'graph_sha256': body['graph_sha256'], 'snapshot_sha256': body['snapshot_sha256']}).status_code == 200
    assert c.post('/api/walk/practice_1/complete', json={'code': c.code,
        'graph_sha256': body['graph_sha256'], 'snapshot_sha256': body['snapshot_sha256']}).json['practice'] is True
    assert c.get('/api/walk/practice_1?code=' + c.code).json['completed'] is True
    assert '<span id="snapshot-name">Practice 1</span>' in c.get('/annotate/practice_1').text
    coverage = c.get('/api/coverage').json
    assert coverage['pages'] == 1 and all(not p['page'].startswith('practice_') for p in coverage['detail'])
    assert c.get('/api/coverage/practice_1').status_code == 404
    # Explicit --sites cannot bypass exclusion in analysis export.
    from export_annotations import export as analysis_export
    with pytest.raises(ValueError, match='[Pp]ractice'):
        analysis_export(wa.DATA_DIR, tmp_path / 'analysis', ['practice_1'])
    from export_public_annotations import export
    records = export(wa.DATA_DIR, tmp_path / 'public.json')
    assert all(not r['page'].startswith('practice_') for r in records)


def test_stage1_expired_token_and_html_form(participant, monkeypatch):
    c = participant
    page = c.get('/consent')
    assert page.status_code == 200
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    with store.transaction(wa.DATA_DIR) as db:
        db.execute('UPDATE consent_tokens SET expires = 0')
    assert c.post('/api/code', json={'token': token, 'decision': 'agree'}).status_code == 403
    page = c.get('/consent')
    token = re.search(r'name="token" value="([^"]+)"', page.text).group(1)
    response = c.post('/api/code', data={'token': token, 'decision': 'agree'})
    assert response.status_code == 201 and 'Your study code' in response.text
    assert 'Set-Cookie' not in response.headers
    assert response.headers['Cache-Control'] == 'no-store'


def test_stage2_interrupted_delete_rolls_back_and_retry_finishes(participant, monkeypatch):
    c = participant
    with monkeypatch.context() as patch:
        def interrupted(*args):
            raise RuntimeError('database deletion interrupted')
        patch.setattr(wa, 'purge', interrupted)
        assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 503
    assert c.code in wa._load_codes()  # study transaction rolled back
    assert c.get('/api/annotations/page1?code=' + c.code).status_code == 200
    assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200
    assert c.code not in wa._load_codes()


def test_stage4_numbers_randomized_once_across_pages(participant, tmp_path, monkeypatch):
    import export_public_annotations as public
    from flask import g
    from test_guided_walk import walk
    c = participant
    second = wa.app.test_client()
    with wa.app.app_context(), store.transaction(wa.DATA_DIR) as db:
        g.annotation_db = db
        second.code = wa.issue_code()
    write_page(wa.DATA_DIR / 'page2')
    for person in (c, second):
        for page in ('page1', 'page2'):
            assert person.get('/api/walk/' + page + '?code=' + person.code).status_code == 200
    shuffles = []
    class Reverse:
        def shuffle(self, values):
            shuffles.append(len(values))
            values.reverse()
    monkeypatch.setattr(public.secrets, 'SystemRandom', Reverse)
    records = public.export(wa.DATA_DIR, tmp_path / 'public.json')
    assert shuffles == [2, 4]  # assignment order and output record order
    assert {r['participant'] for r in records} == {1, 2}
    assert all({r['page'] for r in records if r['participant'] == number} == {'page1', 'page2'} for number in (1, 2))
