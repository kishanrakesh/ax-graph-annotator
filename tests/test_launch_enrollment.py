import re
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import web_annotator as wa
import annotation_store as store
from consent_helpers import issue
from test_prelaunch import participant


def token(client):
    return re.search(r'name="token" value="([^"]+)"', client.get('/consent').text).group(1)


def test_cap_survives_withdrawal_and_keeps_existing_codes(participant, monkeypatch):
    monkeypatch.setenv('ENROLLMENT_LIMIT', '2')
    stale = token(participant)
    second = issue(participant).json['code']
    assert participant.post('/api/withdraw', json={'code': second, 'confirm': True}).status_code == 200
    assert participant.post('/api/code', json={'token': stale, 'decision': 'agree'}).status_code == 409
    full = participant.get('/consent')
    assert 'The study is full' in full.text and 'name="token"' not in full.text
    assert participant.post('/api/code/check', json={'code': participant.code}).json['ok']
    with store.transaction(wa.DATA_DIR) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 2
        assert [r[1] for r in db.execute('PRAGMA table_info(enrollment_count)')] == ['singleton', 'total']


def test_stale_consent_and_concurrent_last_slot(participant, monkeypatch):
    monkeypatch.setenv('ENROLLMENT_LIMIT', '2')
    tokens = [token(participant), token(participant)]
    def enroll(value):
        return wa.app.test_client().post('/api/code', json={'token': value, 'decision': 'agree'}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(enroll, tokens)) == [201, 409]
    with store.transaction(wa.DATA_DIR) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 2


def test_decline_does_not_count_and_limit_is_configurable(participant, monkeypatch):
    monkeypatch.setenv('ENROLLMENT_LIMIT', '1')
    assert 'The study is full' in participant.get('/consent').text
    monkeypatch.setenv('ENROLLMENT_LIMIT', '3')
    t = token(participant)
    assert participant.post('/api/code', json={'token': t, 'decision': 'decline'}).status_code == 403
    assert issue(participant).status_code == 201
    assert issue(participant).status_code == 201
    assert 'The study is full' in participant.get('/consent').text


def test_existing_enrollment_bootstraps_without_recounting_withdrawals(participant, monkeypatch):
    # Model first launch on a database issued by the prelaunch app.
    with store.transaction(wa.DATA_DIR) as db:
        db.execute("INSERT INTO withdrawals VALUES ('ZZZZ-ZZZZ')")
    with store.transaction(wa.DATA_DIR) as db:
        db.execute('DELETE FROM enrollment_count')
        db.execute('PRAGMA user_version = 1')  # Model the one-time schema migration.
    monkeypatch.setenv('ENROLLMENT_LIMIT', '2')
    assert 'The study is full' in participant.get('/consent').text
    with store.transaction(wa.DATA_DIR) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 2
