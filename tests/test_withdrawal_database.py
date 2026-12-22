"""One-database withdrawal/recovery regressions; all lifecycle cases run on both backends."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import annotation_store as store
import web_annotator as wa
from consent_helpers import issue
from test_heroku_backends import backend, postgres_server, postgres_url
from test_guided_walk import save_pair, review, complete, write_page
from test_launch_enrollment import token
from test_launch_review import trio
from export_annotations import export as analysis_export
from export_public_annotations import export as public_export


class Connection:
    def __init__(self, db, fail=None):
        self.db, self.fail = db, fail

    def execute(self, sql, parameters=()):
        if self.fail == 'read' and sql.startswith('SELECT code FROM withdrawals'):
            raise OSError('unreadable withdrawal list')
        result = self.db.execute(sql, parameters)
        if self.fail == 'insert' and sql.startswith('INSERT INTO withdrawals'):
            raise OSError('insert failed after mutation')
        return result

    def commit(self):
        if self.fail == 'commit':
            raise OSError('commit failed')
        self.db.commit()
        if self.fail == 'uncertain':
            raise OSError('connection lost after commit')

    def __getattr__(self, name):
        return getattr(self.db, name)


def wrap_connections(monkeypatch, failure):
    original, begin = store.connect, store.begin
    monkeypatch.setattr(store, 'connect', lambda data: Connection(original(data), failure))
    monkeypatch.setattr(store, 'begin', lambda db: begin(db.db if isinstance(db, Connection) else db))


def seed(c, data):
    assert save_pair(c).status_code == 201
    assert review(c, state='targets').status_code == 200
    assert review(c, 'later', 'none').status_code == 200
    assert complete(c).status_code == 200
    with store.transaction(data) as db:
        db.execute('INSERT INTO optional_review_draws VALUES (?, ?, ?)', ('page1', c.code, '{}'))
        db.execute('INSERT INTO optional_review_answers VALUES (?, ?, ?, ?)', ('page1', c.code, 0, 'yes'))


def rows(data):
    from reapply_withdrawals import TABLES
    with store.transaction(data) as db:
        return {t: [tuple(r) for r in db.execute(f'SELECT * FROM {t}')] for t in TABLES}


@pytest.mark.parametrize('failure', ['insert', 'purge', 'commit'])
def test_withdrawal_rolls_back_every_failure(backend, monkeypatch, failure):
    c, data = backend
    seed(c, data)
    before = rows(data)
    with monkeypatch.context() as patch:
        wrap_connections(patch, failure)
        if failure == 'purge':
            original = wa.purge
            def fail(db, codes):
                original(db, codes)
                raise OSError('purge failed after deletions')
            patch.setattr(wa, 'purge', fail)
        response = c.post('/api/withdraw', json={'code': c.code, 'confirm': True})
        assert response.status_code == 503
        assert response.json == {'error': 'Withdrawal could not be saved. Please try again.'}
    assert rows(data) == before
    with store.transaction(data) as db:
        assert not db.execute('SELECT code FROM withdrawals').fetchall()


def test_repeat_and_uncertain_commit_are_safe(backend, monkeypatch):
    c, data = backend
    seed(c, data)
    with monkeypatch.context() as patch:
        wrap_connections(patch, 'uncertain')
        assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 503
    for _ in range(2):
        assert c.post('/api/withdraw', json={'code': c.code, 'confirm': True}).status_code == 200
    assert not any(rows(data).values())
    with store.transaction(data) as db:
        assert [tuple(r) for r in db.execute('SELECT code FROM withdrawals')] == [(c.code,)]
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 1
        if os.environ.get('DATABASE_URL'):
            columns = [r[0] for r in db.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'withdrawals'")]
        else:
            columns = [r[1] for r in db.execute('PRAGMA table_info(withdrawals)')]
        assert columns == ['code']
    assert not (data.parent / '.withdrawals').exists()


@pytest.mark.parametrize('reader', ['check', 'issue', 'analysis', 'public'])
def test_unreadable_list_refuses_readers(backend, monkeypatch, tmp_path, reader):
    c, data = backend
    stale = token(c)
    trio(c)
    with monkeypatch.context() as patch:
        wrap_connections(patch, 'read')
        if reader in ('check', 'issue'):
            response = c.post('/api/code/check', json={'code': c.code}) if reader == 'check' else c.post(
                '/api/code', json={'decision': 'agree', 'token': stale})
            assert response.status_code >= 500
        else:
            output = tmp_path / reader
            with pytest.raises(OSError, match='unreadable'):
                (analysis_export if reader == 'analysis' else public_export)(data, output)
            assert not output.exists()


@pytest.mark.parametrize('exporter', [analysis_export, public_export])
@pytest.mark.parametrize('hold', ['env', 'file'])
def test_export_recovery_hold(backend, monkeypatch, tmp_path, exporter, hold):
    c, data = backend
    trio(c)
    monkeypatch.chdir(tmp_path)
    if hold == 'env':
        monkeypatch.setenv('RECOVERY_HOLD', '')  # Presence is sufficient.
    else:
        (tmp_path / 'RECOVERY_HOLD').touch()
    output = tmp_path / 'export'
    with pytest.raises(RuntimeError, match='Recovery hold'):
        exporter(data, output)
    assert not output.exists()


@pytest.mark.parametrize("dyno", ["web.1", ""])
def test_dyno_without_database_refuses_startup(tmp_path, dyno):
    env = {**os.environ, 'DYNO': dyno, 'PYTHONPATH': str(Path(wa.__file__).parent)}
    env.pop('DATABASE_URL', None)
    result = subprocess.run([sys.executable, '-c', 'import web_annotator'], cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode != 0
    assert b'durable DATABASE_URL' in result.stderr
    assert not (tmp_path / 'data').exists()


def test_total_missing_after_migration_is_not_recounted(backend):
    c, data = backend
    with store.transaction(data) as db:
        db.execute('DELETE FROM enrollment_count')
    assert c.get('/consent').status_code >= 500
    with store.transaction(data) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone() is None


def test_missing_list_after_migration_is_not_recreated(backend):
    c, data = backend
    with store.transaction(data) as db:
        db.execute('DROP TABLE withdrawals')
    assert c.post('/api/code/check', json={'code': c.code}).status_code >= 500


def test_enrollment_exact_104_105_and_stale_consent(backend):
    c, data = backend
    with store.transaction(data) as db:
        db.execute('UPDATE enrollment_count SET total = 104')
    stale = token(c)
    assert issue(c).status_code == 201
    assert c.post('/api/code', json={'token': stale, 'decision': 'agree'}).status_code == 409
    assert 'The study is full' in c.get('/consent').text
    assert c.post('/api/code/check', json={'code': c.code}).json['ok']
    with store.transaction(data) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 105


def test_104_and_105_filled_slots_stop_new_consents(backend):
    c, data = backend
    # Real validated completions on one page, mirrored across 35 synthetic pages.
    trio(c)
    source = data / 'page1'
    import shutil
    for i in range(2, 36):
        shutil.copytree(source, data / f'page{i}')
    with store.transaction(data) as db:
        for i in range(2, 36):
            for table, cols in [('walks', 'code, record'), ('completions', 'code')]:
                db.execute(f'INSERT INTO {table}(snapshot, {cols}) SELECT ?, {cols} FROM {table} WHERE snapshot = ?', (f'page{i}', 'page1'))
            # Source was completed with labels; reproduce valid annotation records.
            for row in db.execute('SELECT record FROM annotations WHERE snapshot = ?', ('page1',)).fetchall():
                db.execute('INSERT INTO annotations(snapshot, record) VALUES (?, ?)', (f'page{i}', row[0]))
        last = db.execute('SELECT code FROM completions WHERE snapshot = ?', ('page35',)).fetchone()[0]
        db.execute('DELETE FROM completions WHERE snapshot = ? AND code = ?', ('page35', last))
    stale = token(c)  # 104/105 slots; fewer than 105 people.
    assert stale
    with store.transaction(data) as db:
        db.execute('INSERT INTO completions(snapshot, code) VALUES (?, ?)', ('page35', last))
    assert 'The study is full' in c.get('/consent').text
    assert c.post('/api/code', json={'token': stale, 'decision': 'agree'}).status_code == 409
    assert c.post('/api/code/check', json={'code': c.code}).json['ok']


def test_recruitment_hold_keeps_existing_codes_working(backend, monkeypatch):
    c, data = backend
    stale = token(c)
    monkeypatch.setenv('RECRUITMENT_HOLD', '')
    assert 'The study is full' in c.get('/consent').text
    assert c.post('/api/code', json={'token': stale, 'decision': 'agree'}).status_code == 409
    assert c.post('/api/code/check', json={'code': c.code}).json['ok']
    with store.transaction(data) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 1


def test_migration_initializes_total_once_and_preserves_existing_aggregate(backend):
    c, data = backend
    with store.transaction(data) as db:
        # Simulate a pre-migration study DB with a validated in-database history.
        db.execute('CREATE TABLE IF NOT EXISTS withdrawals (code TEXT PRIMARY KEY)')
        db.execute("INSERT INTO withdrawals VALUES ('ZZZZ-ZZZZ')")
        db.execute('DELETE FROM enrollment_count')
        if os.environ.get('DATABASE_URL'):
            db.execute('DELETE FROM schema_migrations WHERE version = 2')
        else:
            db.execute('PRAGMA user_version = 1')
    with store.transaction(data) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 2
        db.execute('UPDATE enrollment_count SET total = 104')
        if os.environ.get('DATABASE_URL'):
            db.execute('DELETE FROM schema_migrations WHERE version = 2')
        else:
            db.execute('PRAGMA user_version = 1')
    with store.transaction(data) as db:
        assert db.execute('SELECT total FROM enrollment_count').fetchone()[0] == 104
