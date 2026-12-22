"""Launch lifecycle on both real storage backends; Postgres runs outside sandbox."""
import annotation_store as store
import web_annotator as wa
from test_heroku_backends import backend, postgres_url, postgres_server
from test_launch_review import trio, get_review


def test_launch_enrollment_backend(backend, monkeypatch):
    c, data = backend
    monkeypatch.setenv('ENROLLMENT_LIMIT', '1')
    assert 'The study is full' in c.get('/consent').text
    assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200
    with store.transaction(data) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 1
    assert 'The study is full' in c.get('/consent').text


def test_launch_optional_review_backend(backend):
    c, data = backend
    assert get_review(c).status_code == 409
    trio(c)
    body = get_review(c).json
    assert body['pairs']
    assert c.post('/api/optional-review/page1', json={'code': c.code, 'pair_index': 0, 'answer': 'unsure',
        'graph_sha256': body['graph_sha256'], 'snapshot_sha256': body['snapshot_sha256']}).status_code == 200
    assert get_review(c).json['pairs'][0]['answer'] == 'unsure'
    assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200
    with store.transaction(data) as db:
        for table in ('optional_review_draws', 'optional_review_answers'):
            assert not db.execute(f'SELECT * FROM {table} WHERE code = ?', (c.code,)).fetchall()
