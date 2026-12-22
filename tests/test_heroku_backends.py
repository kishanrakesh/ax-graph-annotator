from consent_helpers import issue
"""Same annotation lifecycle on SQLite and an isolated pgserver database.

All server/runtime data stays in this worktree. Sandbox socket bind denial and an overlong Unix socket path are skipped; missing dependencies, SQL errors and startup failures fail.
"""
import errno
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import psycopg
import pytest

from test_guided_walk import write_page, save_pair, review, walk, complete
import annotation_store as store
from export_annotations import export
import web_annotator as wa

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def postgres_server():
    with tempfile.TemporaryDirectory(prefix=".heroku-pg-", dir=REPO) as folder:
        runtime = Path(folder) / "run"
        runtime.mkdir(mode=0o700)
        previous = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = str(runtime)
        try:
            # Check the precise sandbox limitation before pgserver registers any
            # cleanup handlers. Its lock path is computed at import time.
            if len(os.fsencode(runtime / "probe")) >= 104:
                pytest.skip("UNVERIFIED: run folder exceeds Unix socket path limit")
            with socket.socket(socket.AF_UNIX) as probe:
                try:
                    probe.bind(str(runtime / "probe"))
                except PermissionError as error:
                    if error.errno not in (errno.EPERM, errno.EACCES):
                        raise
                    pytest.skip(f"UNVERIFIED: pgserver Unix socket bind blocked: {error}")
            (runtime / "probe").unlink()
            import pgserver
            server = pgserver.get_server(Path(folder) / "db", cleanup_mode="delete")
            try:
                yield server
            finally:
                server.cleanup()
        finally:
            if previous is None:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            else:
                os.environ["XDG_RUNTIME_DIR"] = previous


@pytest.fixture
def postgres_url(postgres_server):
    # Each test has its own actual database, with no table cleanup assumptions.
    import uuid
    name = "test_" + uuid.uuid4().hex
    with psycopg.connect(postgres_server.get_uri(), autocommit=True) as db:
        db.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))
    try:
        # Exercise the older scheme used by Heroku too.
        yield postgres_server.get_uri(database=name).replace("postgresql://", "postgres://", 1)
    finally:
        with psycopg.connect(postgres_server.get_uri(), autocommit=True) as db:
            db.execute(psycopg.sql.SQL("DROP DATABASE {} WITH (FORCE)").format(psycopg.sql.Identifier(name)))


@pytest.fixture(params=["sqlite", "postgres"])
def backend(request, monkeypatch):
    with tempfile.TemporaryDirectory(prefix=".heroku-data-", dir=REPO) as folder:
        data = Path(folder) / "data"
        write_page(data / "page1")
        if request.param == "postgres":
            monkeypatch.setenv("DATABASE_URL", request.getfixturevalue("postgres_url"))
        else:
            monkeypatch.delenv("DATABASE_URL", raising=False)
        monkeypatch.setattr(wa, "DATA_DIR", data)
        monkeypatch.setattr(wa, "_GRAPH_INDEX_CACHE", {})
        monkeypatch.setattr(wa, "_SNAPSHOT_SHA_CACHE", {})
        client = wa.app.test_client()
        client.code = issue(client).json["code"]
        # Prove that Postgres requests really persisted in Postgres, rather than
        # passing the same lifecycle test through an unnoticed SQLite fallback.
        if request.param == "postgres":
            assert not (data / "annotations.sqlite3").exists()
            with psycopg.connect(os.environ["DATABASE_URL"]) as db:
                assert db.execute("SELECT code FROM codes").fetchall() == [(client.code,)]
        yield client, data


def test_flask_smoke_and_snapshot_headers(backend):
    client, _ = backend
    assert client.get("/").status_code == 200
    assert save_pair(client).status_code == 201
    assert review(client, state="targets").status_code == 200
    assert review(client, "later", "none").status_code == 200
    assert complete(client).json == {"success": True, "completed": True, "counted": True}
    view = client.get(f"/snapshot/page1/view?code={client.code}")
    assert view.status_code == 200
    assert view.headers["Content-Security-Policy"] == wa.snapshot_safety.CSP
    assert view.headers["X-Content-Type-Options"] == "nosniff"
    assert view.headers["Referrer-Policy"] == "no-referrer"
    assert view.headers["Cache-Control"] == "no-store"


def test_resume_fingerprints_completion_order_and_export(backend):
    client, data = backend
    codes = []
    for index in range(4):  # All four start before the page fills.
        if index:
            client.code = issue(client).json["code"]
        codes.append(client.code)
        assert complete(client).status_code == 422
        assert save_pair(client).status_code == 201
        assert save_pair(client).json["duplicate"]
    for index, code in enumerate(codes):
        client.code = code
        assert review(client, state="targets").status_code == 200
        assert review(client, "later", "unsure").status_code == 200
        assert review(client, current_source="later").status_code == 200
        assert complete(client).json["counted"] == (index < 3)
        assert complete(client).json["counted"] == (index < 3)
    resumed = wa.app.test_client()
    resumed.code = codes[0]
    assert resumed.post("/api/code/check", json={"code": codes[0].lower()}).json == {
        "ok": True, "code": codes[0]}
    body = walk(resumed).json
    assert body["completed"] and body["counted"] and body["current_source"] == "later"
    assert [s["state"] for s in body["sources"]] == ["targets", "unsure"]
    with store.transaction(data) as db:
        record = store.load_walks(db, "page1")[codes[0]]
    assert record["graph_sha256"] == body["graph_sha256"]
    assert record["snapshot_sha256"] == body["snapshot_sha256"]
    assert isinstance(record["completed_at"], str)
    assert client.get("/api/coverage/page1").json["n_completions"] == 4
    output = data.parent / "export"
    assert export(data, output, ["page1"]) == ["page1"]
    annotations = json.loads((output / "page1/annotations.json").read_text())
    assert {a["annotator"] for a in annotations} == set(codes[:3])
    assert set(json.loads((output / "page1/reviews.json").read_text())) == set(codes[:3])
    # A changed capture invalidates both stored review states and completions.
    page = data / "page1/snapshot.html"
    page.write_text(page.read_text() + "<!-- recaptured -->")
    assert not walk(resumed).json["completed"]
    assert all(s["state"] == "unfinished" for s in walk(resumed).json["sources"])
    assert client.get("/api/coverage/page1").json["n_completions"] == 0


def test_failed_transaction_rolls_back_and_releases_connection(backend):
    client, data = backend
    before = wa._load_codes()
    with pytest.raises(RuntimeError, match="interrupted"):
        with store.transaction(data) as db:
            db.execute("INSERT INTO codes VALUES (?, ?)", ("ZZZZ-ZZZZ", "{}"))
            store.replace_annotations(db, "page1", [{"annotator": client.code}])
            raise RuntimeError("interrupted")
    assert wa._load_codes() == before
    assert wa.load_annotations("page1") == []
    # Failed HTTP requests must roll back a write made earlier in that request.
    with pytest.MonkeyPatch.context() as patch:
        def failed_save(*args):
            raise RuntimeError("after annotation insert")
        patch.setattr(wa, "save_walks", failed_save)
        assert save_pair(client).status_code == 500
    assert wa.load_annotations("page1") == []
    assert save_pair(client).status_code == 201
    if os.environ.get("DATABASE_URL"):
        with psycopg.connect(os.environ["DATABASE_URL"]) as db:
            assert db.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                              "AND pid <> pg_backend_pid()").fetchone()[0] == 0


def test_parallel_requests_keep_every_participants_save(backend):
    client, _ = backend
    def participant(_):
        other = wa.app.test_client()
        response = issue(other)
        assert response.status_code == 201
        other.code = response.json["code"]
        assert save_pair(other).status_code == 201
        return other.code
    with ThreadPoolExecutor(max_workers=4) as workers:
        codes = list(workers.map(participant, range(4)))
    assert len(set(codes)) == 4
    assert {a["annotator"] for a in wa.load_annotations("page1")} == set(codes)


def test_database_url_never_silently_falls_back_to_sqlite(monkeypatch):
    # Runs even where the sandbox prevents pgserver binding. On the base this
    # FAILS (DID NOT RAISE) because DATABASE_URL is ignored and SQLite is opened.
    with tempfile.TemporaryDirectory(prefix=".heroku-route-", dir=REPO) as folder:
        monkeypatch.setenv("DATABASE_URL", f"postgres://localhost/missing?host={folder}&connect_timeout=1")
        with pytest.raises(psycopg.OperationalError):
            with store.transaction(folder):
                pass
        assert not (Path(folder) / "annotations.sqlite3").exists()


def test_procfile_gunicorn_boot(request):
    # Probe TCP before requesting pgserver so this skip identifies gunicorn's
    # own binding restriction, separately from the Unix socket restriction.
    try:
        with socket.socket() as probe:
            probe.bind(("0.0.0.0", 0))
            port = probe.getsockname()[1]
    except PermissionError as error:
        if error.errno not in (errno.EPERM, errno.EACCES):
            raise
        pytest.skip(f"UNVERIFIED: gunicorn TCP socket/bind blocked: {error}")
    url = request.getfixturevalue("postgres_url")
    command = (REPO / "Procfile").read_text().strip().removeprefix("web: ")
    command = command.replace("$PORT", str(port))
    # Execute the exact Procfile arguments with this interpreter's gunicorn.
    arguments = shlex.split(command)
    assert arguments.pop(0) == "gunicorn"
    env = {**os.environ, "DATABASE_URL": url, "PORT": str(port), "FLASK_DEBUG": "0"}
    with tempfile.TemporaryFile(mode="w+", dir=REPO) as log:
        process = subprocess.Popen([sys.executable, "-m", "gunicorn", *arguments],
                                   cwd=REPO, env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    log.seek(0)
                    pytest.fail(f"gunicorn exited during startup: {log.read()}")
                try:
                    with urlopen(f"http://127.0.0.1:{port}/", timeout=1) as response:
                        assert response.status == 200
                    break
                except (URLError, TimeoutError):
                    time.sleep(.1)
            else:
                log.seek(0)
                pytest.fail(f"gunicorn did not serve HTTP: {log.read()}")
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def test_procfile_keeps_study_codes_out_of_logs_under_heroku_env(request):
    # Heroku's Python buildpack sets GUNICORN_CMD_ARGS="--access-logfile -" in every
    # dyno (seen in the live dyno's environment, 10 Nov 2026), which turns gunicorn's
    # access log back on unless the Procfile names the access log itself. Study codes
    # travel in query strings, so an access-log line puts a code in Heroku's log, where
    # the router's lines carry visitor IPs. The Procfile must win over that variable.
    try:
        with socket.socket() as probe:
            probe.bind(("0.0.0.0", 0))
            port = probe.getsockname()[1]
    except PermissionError as error:
        if error.errno not in (errno.EPERM, errno.EACCES):
            raise
        pytest.skip(f"UNVERIFIED: gunicorn TCP socket/bind blocked: {error}")
    url = request.getfixturevalue("postgres_url")
    command = (REPO / "Procfile").read_text().strip().removeprefix("web: ")
    arguments = shlex.split(command.replace("$PORT", str(port)))
    assert arguments.pop(0) == "gunicorn"
    env = {**os.environ, "DATABASE_URL": url, "PORT": str(port), "FLASK_DEBUG": "0",
           "GUNICORN_CMD_ARGS": "--access-logfile -"}
    code = "regressioncodeinquery"
    with tempfile.TemporaryFile(mode="w+", dir=REPO) as log:
        process = subprocess.Popen([sys.executable, "-m", "gunicorn", *arguments],
                                   cwd=REPO, env=env, stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 15
            while True:
                if process.poll() is not None:
                    log.seek(0)
                    pytest.fail(f"gunicorn exited during startup: {log.read()}")
                try:
                    with urlopen(f"http://127.0.0.1:{port}/api/snapshots?code={code}", timeout=1) as response:
                        response.read()
                    break
                except HTTPError:
                    break   # the server answered; an error status is still a logged request
                except (URLError, TimeoutError):
                    if time.monotonic() > deadline:
                        log.seek(0)
                        pytest.fail(f"gunicorn did not serve HTTP: {log.read()}")
                    time.sleep(.1)
            time.sleep(.5)   # gunicorn writes the access line just after the response
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        log.seek(0)
        output = log.read()
    assert code not in output, f"the study code reached gunicorn's log:\n{output}"


def test_union_live_list_after_study_restore(backend):
    from reapply_withdrawals import reapply
    client, data = backend
    assert save_pair(client).status_code == 201
    with store.transaction(data) as db:
        records = [tuple(r) for r in db.execute('SELECT code, record FROM codes')]
    assert client.post('/api/withdraw', json={'code': client.code, 'confirm': True}).status_code == 200
    # A validated live-only code is unioned back after restoring older study rows.
    state = {'withdrawals': [client.code], 'enrollment_total': 1}
    with store.transaction(data) as db:
        db.execute('DELETE FROM withdrawals')
        db.executemany('INSERT INTO codes VALUES (?, ?)', records)
    assert reapply(data, [state]) == 1
    assert not client.post('/api/code/check', json={'code': client.code}).json['ok']
    with store.transaction(data) as db:
        assert store.withdrawn_codes(db) == {client.code}
        assert not db.execute('SELECT code FROM codes').fetchall()
