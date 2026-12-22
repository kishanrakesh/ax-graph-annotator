"""
Web-based Annotation Server for Crowdsourcing

Serves static HTML snapshots and provides REST API for annotations.
Reuses the existing annotator.js for the UI.

Usage:
    python app/web_annotator.py
    python app/web_annotator.py --port 8080 --debug

Arguments:
    --port   Port to run server on (default: 5000)
    --host   Host to bind to (default: 0.0.0.0)
    --debug  Run in debug mode
    
Then open: http://localhost:<port>
"""

from flask import Flask, render_template, request, jsonify, send_from_directory, send_file, g, has_app_context, redirect, abort
from pathlib import Path
import json
import sys
from datetime import datetime, timezone
import argparse
import re
import secrets
import os
import time
import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from collections import Counter, defaultdict

# Import graph-alignment helpers from xpath_annotator
sys.path.insert(0, str(Path(__file__).parent))
from xpath_annotator import normalize_xpath, interactive_widget_roles
import click_resolution
import guided_walk
import annotation_store as store
import snapshot_safety
import optional_review
import guide_page
import practice
from reapply_withdrawals import purge

app = Flask(__name__, 
            template_folder='../templates',
            static_folder='../static')
# No CORS: the tool's pages only ever call their own address, so no other website gets
# permission to read the API (DMT's software review, 10 Nov 2026; tests/test_https_only.py).

# Configuration
DATA_DIR = Path("data")
APP_DIR = Path(__file__).resolve().parent   # absolute: Flask resolves a relative directory against app/, not the cwd

store.require_durable_storage()

# Initialize the production schema at worker startup, then close the connection.
if os.environ.get("DATABASE_URL"):
    with store.transaction(DATA_DIR):
        pass


@app.before_request
def https_only():
    """Heroku's router ends TLS and passes the visitor's scheme in X-Forwarded-Proto.
    A plain-http visit goes to the same address on https before anything else runs;
    308 keeps a POST a POST. Without the header (a local run) nothing changes."""
    if request.headers.get("X-Forwarded-Proto", "").lower() == "http":
        return redirect("https://" + request.url.split("://", 1)[1], code=308)


@app.after_request
def stay_on_https(response):
    """HSTS: browsers that got an https reply use only https here for the next year."""
    if request.headers.get("X-Forwarded-Proto", "").lower() == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


# GET routes that write: the optional review's draw (a saved draw locks the code's first pass), the first-open time
# behind page durations, and the consent form's token. Flask answers HEAD on every GET route by running the GET
# handler and dropping the body, so a bodyless HEAD used to save a draw and lock a first pass (Sol's audit, 20 Dec
# 2026). HEAD is refused on these; tests/test_head_changes_nothing.py fails if any other GET route's HEAD writes.
WRITING_GETS = {"api_optional_review", "api_get_walk", "view_snapshot", "consent"}


@app.before_request
def head_changes_nothing():
    if request.method == "HEAD" and request.endpoint in WRITING_GETS:
        response = app.make_response(("", 405))
        response.headers["Allow"] = "GET" if request.endpoint != "api_optional_review" else "GET, POST"
        return response


@app.before_request
def begin_storage_request():
    if request.path != "/api/withdraw" and request.path.startswith(("/api/", "/snapshot/")) and "/assets/" not in request.path:
        g.annotation_db = store.connect(DATA_DIR)
        store.begin(g.annotation_db)


@app.after_request
def finish_storage_request(response):
    db = g.get("annotation_db")
    if db is not None:
        if response.status_code < 400:
            db.commit()
        else:
            db.rollback()
    return response


@app.teardown_request
def close_storage_request(error):
    db = g.pop("annotation_db", None)
    if db is not None:
        db.rollback()  # Also handles an exception before after_request ran.
        db.close()


_active_database = ContextVar("annotation_database", default=None)


@contextmanager
def database():
    """Reuse the request's transaction; scripts can open an explicit session too."""
    if has_app_context() and g.get("annotation_db") is not None:
        yield g.annotation_db
    elif _active_database.get() is not None:
        yield _active_database.get()
    else:
        with store.transaction(DATA_DIR) as db:
            token = _active_database.set(db)
            try:
                yield db
            finally:
                _active_database.reset(token)


def _annotators_per_page(default: int = 3) -> int:
    """Coverage target from the frozen config (annotation.annotators_per_page)."""
    try:
        import yaml
        cfg = yaml.safe_load(
            (Path(__file__).resolve().parents[1] / "configs" / "experiment.yaml")
            .read_text(encoding="utf-8"))
        return int(cfg["annotation"]["annotators_per_page"])
    except Exception:
        return default


ANNOTATORS_PER_PAGE = _annotators_per_page()


# ---------------------------------------------------------------------
# Study codes (decided 2026-10-20): each volunteer gets a random code from the server and
# nothing links a code to a person. A code is the ONLY way to see or change your own labels;
# no request ever returns anyone else's. A lost code cannot be recovered.
# ---------------------------------------------------------------------

_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L


def _load_codes() -> dict:
    with database() as db:
        return {row[0]: json.loads(row[1]) for row in db.execute("SELECT code, record FROM codes")}


def normalize_code(code) -> str:
    raw = re.sub(r"[^A-Za-z0-9]", "", code or "").upper()
    return f"{raw[:4]}-{raw[4:]}" if len(raw) == 8 else ""


class EnrollmentFull(Exception):
    pass


def enrollment_limit():
    return max(0, int(os.environ.get('ENROLLMENT_LIMIT', '105')))


def enrollment_total(db):
    row = db.execute('SELECT total FROM enrollment_count WHERE singleton = 1').fetchone()
    if row is None:
        raise RuntimeError('Enrollment total unavailable; recruitment stays closed.')
    return row[0]


def recruitment_closed(db):
    # Always require the list, even if no pages have any completions yet.
    withdrawn_codes(db)
    if 'RECRUITMENT_HOLD' in os.environ or enrollment_total(db) >= enrollment_limit():
        return True
    pages = [p.name for p in DATA_DIR.iterdir() if p.is_dir() and not is_practice(p.name)
             and (p / 'page.graph.json').exists() and (p / 'snapshot.html').exists()]
    return bool(pages) and all(page_is_full(page) for page in pages)


def issue_code() -> str:
    with database() as db:
        if recruitment_closed(db):
            raise EnrollmentFull()
        codes = _load_codes()
        while True:
            raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
            code = f"{raw[:4]}-{raw[4:]}"
            if code not in codes and code not in withdrawn_codes(db):
                break
        record = {"issued_at": datetime.utcnow().isoformat(), "consented": True}
        db.execute("INSERT INTO codes VALUES (?, ?)", (code, json.dumps(record)))
        db.execute('UPDATE enrollment_count SET total = total + 1 WHERE singleton = 1')
        return code


def valid_code(code) -> str:
    """The normalized code if the server issued it, else ''."""
    code = normalize_code(code)
    return code if code and code not in withdrawn_codes() and code in _load_codes() else ""


def withdrawn_codes(db=None):
    if db is not None:
        return store.withdrawn_codes(db)
    with database() as caller:
        return store.withdrawn_codes(caller)


_NO_CODE = {"error": "A valid study code is required."}


# ---------------------------------------------------------------------
# Helper Functions
# ---------------------------------------------------------------------

def is_practice(snapshot_id):
    return snapshot_id.startswith('practice_')


# A study capture's folder is <sample>__<site>__<version> (scripts/main_capture_configs.py, app/screen.py
# --site-variants), e.g. sample__example_test__seeded_login. Volunteers see the site and version instead.
VERSION_WORDS = {"logged_out": "logged out", "seeded_login": "logged in", "seeded_search": "after a search"}


def page_name(snapshot_id):
    """The page's name in the page list and the top bar: "Practice 1", "example.test (logged in)". Built from the
    folder name alone; any other folder (the pilot pages) reads as before, e.g. "Twitter Page"."""
    parts = snapshot_id.split("__")
    if not is_practice(snapshot_id) and len(parts) == 3 and parts[1] and parts[2] in VERSION_WORDS:
        return f"{parts[1].replace('_', '.')} ({VERSION_WORDS[parts[2]]})"
    return snapshot_id.replace("_", " ").title()


def get_available_snapshots(annotator=''):
    """Scan data directory for available snapshots."""
    snapshots = []
    
    for website_dir in DATA_DIR.iterdir():
        if not website_dir.is_dir():
            continue
        
        manifest_path = website_dir / "manifest.json"
        snapshot_path = website_dir / "snapshot.html"
        
        if not snapshot_path.exists():
            continue
        if closed_to(website_dir.name, annotator):
            continue  # Full pages are listed only for codes that already have work on them.

        # Load metadata
        metadata = {}
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                metadata = {
                    "url": manifest.get("url", "Unknown"),
                    "timestamp": manifest.get("timestamp", "Unknown")
                }
            except:
                pass
        
        # Count only this code's own annotations. Participants never see how much
        # anyone else has annotated, so no total is computed or sent.
        my_annotation_count = len(load_annotations(website_dir.name, annotator)) if annotator else 0

        snapshots.append({
            "id": website_dir.name,
            "name": page_name(website_dir.name),
            "path": str(website_dir),
            "url": metadata.get("url", "Unknown"),
            "timestamp": metadata.get("timestamp", "Unknown"),
            "my_annotation_count": my_annotation_count,
            "has_graph": (website_dir / "page.graph.json").exists(),
            "practice": is_practice(website_dir.name),  # listed in the tutorial, above the study pages
        })
    
    # Need-first order (Kishan, 22 Dec 2026 11:07; docs/DEVIATIONS.md): the practice pages, then the pages this code
    # has started and not completed, then the rest, the pages the fewest people have worked on first, ties in an
    # order fixed for this code. Which pages are listed is unchanged, and no count is sent.
    def order(snapshot):
        page = snapshot["id"]
        if snapshot["practice"]:
            return (0, [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", page)])
        if annotator and has_work(page, annotator) and annotator not in completed_codes(page):
            return (1, 0, tie_order(annotator, page))
        return (2, people_with_work(page), tie_order(annotator, page))
    return sorted(snapshots, key=order)


def people_with_work(snapshot_id):
    """How many codes have work on the page, in has_work's sense: a saved answer or a saved target (a completed walk
    has both). Withdrawn codes are left out. It only orders the page list; nobody is shown it."""
    codes = {code for code, record in load_walks(snapshot_id).items() if record.get("states")}
    codes |= {annotation.get("annotator") for annotation in load_annotations(snapshot_id)}
    return len(codes - set(withdrawn_codes()) - {None, ""})


def tie_order(code, snapshot_id):
    """Where a page goes among pages with the same count: fixed for one code on every load and in every process,
    different between codes (SHA-256, not Python's hash(), which changes between processes)."""
    return hashlib.sha256(f"{code}\n{snapshot_id}".encode()).hexdigest()


def load_annotations(snapshot_id: str, annotator: str = None):
    """Load existing annotations for a snapshot, optionally filtered by annotator."""
    with database() as db:
        return store.load_annotations(db, snapshot_id, annotator)


def save_annotations(snapshot_id: str, annotations: list):
    """Save annotations for a snapshot."""
    with database() as db:
        store.replace_annotations(db, snapshot_id, annotations)
    return True


def load_graph_xpaths(snapshot_id: str):
    """Load graph XPaths (normalized) for validation and alignment."""
    graph_path = DATA_DIR / snapshot_id / "page.graph.json"
    if not graph_path.exists():
        return {}
    
    try:
        graph = json.loads(graph_path.read_text(encoding="utf-8"))
        return {
            normalize_xpath(node.get("xpath", "")): node["id"]
            for node in graph.get("nodes", [])
            if node.get("xpath")
        }
    except:
        return {}


_GRAPH_INDEX_CACHE = {}   # resolved path -> (file stamp, GraphIndex)
_SNAPSHOT_SHA_CACHE = {}  # resolved path -> (file stamp, sha256)
_WIDGET_ROLES = None


def graph_index(snapshot_id: str):
    """The click-resolution index for a snapshot's graph (reloaded when the file changes), or None."""
    graph_path = DATA_DIR / snapshot_id / "page.graph.json"
    if not graph_path.exists():
        return None
    stat = graph_path.stat()
    stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
    key = graph_path.resolve()
    cached = _GRAPH_INDEX_CACHE.get(key)
    if not cached or cached[0] != stamp:
        cached = (stamp, click_resolution.load_graph_index(graph_path))
        _GRAPH_INDEX_CACHE[key] = cached
    return cached[1]


def snapshot_sha256(snapshot_id: str) -> str:
    import hashlib
    path = DATA_DIR / snapshot_id / "snapshot.html"
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
    key = path.resolve()
    cached = _SNAPSHOT_SHA_CACHE.get(key)
    if not cached or cached[0] != stamp:
        cached = (stamp, hashlib.sha256(path.read_bytes()).hexdigest())
        _SNAPSHOT_SHA_CACHE[key] = cached
    return cached[1]


def widget_roles() -> set:
    global _WIDGET_ROLES
    if _WIDGET_ROLES is None:
        _WIDGET_ROLES = interactive_widget_roles()
    return _WIDGET_ROLES


def resolve_click(snapshot_id: str, xpath: str, kind: str, text: str = None) -> dict:
    index = graph_index(snapshot_id)
    if index is None:
        return {"ok": False, "reason": "This page has no graph yet, so it can't be annotated."}
    return click_resolution.resolve(index, xpath, kind, text, widget_roles())


def walk_sources(snapshot_id):
    """The page's walk, capped at guided_walk.WALK_CAP: every consumer (the walk, completion,
    the optional review, both exports) reads this one list, so all see the same sources.
    The cap never applies to a practice page: it walks every source."""
    graph = json.loads((DATA_DIR / snapshot_id / "page.graph.json").read_text(encoding="utf-8"))
    if is_practice(snapshot_id):
        return guided_walk.sources(graph, widget_roles())
    return guided_walk.walk(graph, widget_roles(), snapshot_id)


def load_walks(snapshot_id):
    with database() as db:
        return store.load_walks(db, snapshot_id)


def save_walks(snapshot_id, walks):
    with database() as db:
        store.replace_walks(db, snapshot_id, walks)


def fingerprints(snapshot_id):
    return {"graph_sha256": graph_index(snapshot_id).sha256,
            "snapshot_sha256": snapshot_sha256(snapshot_id)}


def record_page_open(snapshot_id, code):
    with database() as db:
        db.execute('INSERT INTO page_times(snapshot, code, first_opened_at) VALUES (?, ?, ?) '
                   'ON CONFLICT(snapshot, code) DO NOTHING',
                   (snapshot_id, code, datetime.now(timezone.utc).isoformat()))


def current_walk(snapshot_id, code):
    record = load_walks(snapshot_id).get(code, {})
    hashes = fingerprints(snapshot_id)
    if any(record.get(k) != v for k, v in hashes.items()):
        return {**hashes, "states": {}}
    return record


def source_pairs(snapshot_id, code, source_id):
    hashes = fingerprints(snapshot_id)
    return [a for a in load_annotations(snapshot_id, code)
            if (a.get("graph_mapping") or {}).get("source_id") == source_id
            and all(a.get(k) == v for k, v in hashes.items())]


def current_pair_counts(snapshot_id):
    hashes = fingerprints(snapshot_id)
    counts = defaultdict(Counter)
    for annotation in load_annotations(snapshot_id):
        if all(annotation.get(k) == v for k, v in hashes.items()):
            source_id = (annotation.get("graph_mapping") or {}).get("source_id")
            counts[annotation.get("annotator")][source_id] += 1
    return counts


def invalidate_review(snapshot_id, code, source_id):
    walks = load_walks(snapshot_id)
    record = current_walk(snapshot_id, code)
    record["states"][str(source_id)] = "unfinished"
    record.pop("completed_at", None)
    with database() as db:
        db.execute("DELETE FROM completions WHERE snapshot = ? AND code = ?", (snapshot_id, code))
    walks[code] = record
    save_walks(snapshot_id, walks)


def practice_result(snapshot_id, code, record, sources, completed, events=(), opened=False):
    """The practice page's check (app/practice.py) from this code's own server-confirmed pairs and answers."""
    if not is_practice(snapshot_id):
        return None
    names = {s["node_id"]: s["name"] for s in sources}
    nodes = graph_index(snapshot_id).nodes
    saved, hashes = defaultdict(list), fingerprints(snapshot_id)
    for pair in sorted(load_annotations(snapshot_id, code), key=lambda a: a.get("created_at") or ""):
        mapping = pair.get("graph_mapping") or {}
        if (all(pair.get(k) == v for k, v in hashes.items())
                and mapping.get("source_id") in names and mapping.get("target_id") in nodes):
            saved[names[mapping["source_id"]]].append(" ".join(nodes[mapping["target_id"]]["name"].split()))
    current = record.get("current_source")
    if current not in names:
        current = next((s["node_id"] for s in sources
                        if record.get("states", {}).get(str(s["node_id"]), "unfinished") == "unfinished"),
                       sources[0]["node_id"] if sources else None)
    walk = [{"name": s["name"], "state": record.get("states", {}).get(str(s["node_id"]), "unfinished"),
             "current": s["node_id"] == current} for s in sources]
    return practice.check(snapshot_id, walk, dict(saved), completed, events, opened)


def walk_is_complete(snapshot_id, code, record):
    sources = walk_sources(snapshot_id)
    if not sources or any(record.get(k) != v for k, v in fingerprints(snapshot_id).items()):
        return False
    return guided_walk.is_reviewed(sources, record.get("states", {}), current_pair_counts(snapshot_id)[code])


def completed_codes(snapshot_id):
    if is_practice(snapshot_id) or not (DATA_DIR / snapshot_id / "page.graph.json").exists():
        return []
    records = load_walks(snapshot_id)
    with database() as db:
        ordered = [row[0] for row in db.execute(
            "SELECT code FROM completions WHERE snapshot = ? ORDER BY sequence", (snapshot_id,))]
    if not ordered:
        return []
    sources, hashes = walk_sources(snapshot_id), fingerprints(snapshot_id)
    counts = current_pair_counts(snapshot_id)
    return [code for code in ordered if code in records
            and code not in withdrawn_codes()
            and all(records[code].get(k) == v for k, v in hashes.items())
            and guided_walk.is_reviewed(sources, records[code].get("states", {}), counts[code])]


def shown_source_ids(snapshot_id):
    """The node ids of the page's walk (its shown 50 on a capped page), as strings."""
    return {str(s["node_id"]) for s in walk_sources(snapshot_id)}


def counted_annotations(snapshot_id):
    """Research labels: only the first three currently valid, completed walks, and only pairs whose
    source is in the page's walk. A source outside the walk was never asked about (walk cap)."""
    codes = set(completed_codes(snapshot_id)[:ANNOTATORS_PER_PAGE])
    hashes = fingerprints(snapshot_id)
    shown = shown_source_ids(snapshot_id)
    return [a for a in load_annotations(snapshot_id) if a.get("annotator") in codes
            and str((a.get("graph_mapping") or {}).get("source_id")) in shown
            and all(a.get(k) == v for k, v in hashes.items())]


PAGE_FULL = "This page already has three annotators. Please choose another page."

# First-pass protection (decided by Kishan, 20 Dec 2026 08:59, from the UI and practice jury; docs/DEVIATIONS.md).
REVIEW_NOTICE = ("Opening the optional review makes your answers on this page final. "
                 "Once it shows you its pairs, you can't change them.")
FIRST_PASS_LOCKED = "You opened the optional review, so your answers on this page are final."


def first_pass_locked(snapshot_id, code):
    """True once the optional review has shown this code its pairs on this page. From then on the code's first
    pass on the page is read-only on every write path, so a pair seen in review (others' selections among them)
    can't be copied back into the counted labels. Review answers and withdrawal stay open. A recapture (new
    fingerprints) invalidates the old first pass and its draw together, so the lock ends with them."""
    if not code or is_practice(snapshot_id):
        return False
    with database() as db:
        saved = optional_review.saved_draw(db, snapshot_id, code)
    if not saved or not saved.get("pairs"):
        return False
    page = DATA_DIR / snapshot_id
    if not (page / "page.graph.json").exists() or not (page / "snapshot.html").exists():
        return False
    return all(saved.get(k) == v for k, v in fingerprints(snapshot_id).items())


def page_is_full(snapshot_id):
    """True once the page has its ANNOTATORS_PER_PAGE valid completions."""
    if is_practice(snapshot_id):
        return False
    with database() as db:
        rows = [row[0] for row in db.execute(
            "SELECT code FROM completions WHERE snapshot = ?", (snapshot_id,))]
    return (len(rows) >= ANNOTATORS_PER_PAGE
            and len(completed_codes(snapshot_id)) >= ANNOTATORS_PER_PAGE)


def has_work(snapshot_id, code):
    """A saved target or a saved answer on this page. A saved checklist position alone is not work."""
    if not code:
        return False
    if load_walks(snapshot_id).get(code, {}).get("states"):
        return True
    return bool(load_annotations(snapshot_id, code))


def closed_to(snapshot_id, code):
    """A full page stays open only to codes that already have work on it."""
    return page_is_full(snapshot_id) and not has_work(snapshot_id, code)


# ---------------------------------------------------------------------
# Web Routes
# ---------------------------------------------------------------------

# The tutorial's video, linked from the page list's "Start here" steps and the guide (Step 3). The tool serves it
# itself (launch build, 22 Dec 2026): media/tutorial.mp4, with range requests so the player can seek without
# downloading the whole file. Until the file is in place the page list says "Video: to be added", as before.
TUTORIAL_VIDEO = APP_DIR.parent / "media" / "tutorial.mp4"
TUTORIAL_VIDEO_URL = "/tutorial-video"


@app.route('/')
def index():
    """Main page: the tutorial's first steps, then the available snapshots."""
    return render_template('index.html', video_url=TUTORIAL_VIDEO_URL if TUTORIAL_VIDEO.is_file() else None)


@app.route('/tutorial-video')
def tutorial_video():
    """The tutorial video, whole or by byte range (206 Partial Content); open to anyone, like the guide."""
    if not TUTORIAL_VIDEO.is_file():
        abort(404)
    return send_file(TUTORIAL_VIDEO, mimetype="video/mp4", conditional=True, max_age=3600)


@app.route('/guide')
def guide():
    """The volunteer guide (app/guide/guide.txt). Open to anyone: no study code, nothing recorded."""
    title, subtitle, body = guide_page.render()
    return render_template('guide.html', title=title, subtitle=subtitle, body=body)


@app.route('/guide/examples/<name>')
def guide_example(name):
    """The guide's worked-example pictures."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.png", name):
        abort(404)
    response = send_from_directory(str(guide_page.EXAMPLES_DIR), name)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.route('/annotate/<snapshot_id>')
def annotate(snapshot_id):
    """Annotation interface for a specific snapshot."""
    snapshot_path = DATA_DIR / snapshot_id / "snapshot.html"
    if not snapshot_path.exists():
        return f"Snapshot not found: {snapshot_id}", 404
    
    return render_template('annotate.html', snapshot_id=snapshot_id, page_name=page_name(snapshot_id),
                           practice=practice.instructions(snapshot_id))


# ---------------------------------------------------------------------
# REST API Endpoints
# ---------------------------------------------------------------------

@app.route('/api/snapshots', methods=['GET'])
def api_snapshots():
    """List all available snapshots."""
    snapshots = get_available_snapshots(valid_code(request.args.get('code')))
    return jsonify(snapshots)


@app.route('/api/snapshot/<snapshot_id>', methods=['GET'])
def api_snapshot_content(snapshot_id):
    """Get the HTML content of a snapshot."""
    snapshot_path = DATA_DIR / snapshot_id / "snapshot.html"
    if not snapshot_path.exists():
        return jsonify({"error": "Snapshot not found"}), 404
    
    try:
        content = snapshot_path.read_text(encoding="utf-8")
        return jsonify({
            "id": snapshot_id,
            "content": content
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/snapshot/<snapshot_id>/view', methods=['GET'])
def view_snapshot(snapshot_id):
    """An inert document; only the trusted parent owns the annotation code."""
    snapshot_path = DATA_DIR / snapshot_id / "snapshot.html"
    if not snapshot_path.exists():
        return "Snapshot not found", 404
    if not valid_code(request.args.get("code")):
        return "A valid study code is required. Return to the start page.", 403
    # The optional review shows a page its reviewers already opened; a refused
    # reviewer must not gain a page visit (an empty record in the public export).
    if request.args.get("review") != "1":
        record_page_open(snapshot_id, valid_code(request.args.get("code")))
    response = app.response_class(snapshot_safety.inert_html(snapshot_path.read_text(encoding="utf-8")),
                                  mimetype="text/html")
    response.headers["Content-Security-Policy"] = snapshot_safety.CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route('/snapshot/<snapshot_id>/assets/<path:filename>')
def snapshot_asset(snapshot_id, filename):
    page = (DATA_DIR / snapshot_id).resolve()
    assets = (page / 'assets').resolve()
    if page.parent != DATA_DIR.resolve() or assets.parent != page:
        abort(404)
    response = send_from_directory(str(assets), filename)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = snapshot_safety.CSP
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@app.route('/api/annotations/<snapshot_id>', methods=['GET'])
def api_get_annotations(snapshot_id):
    """Your own annotations for a snapshot. Never anyone else's, and never all of them."""
    annotator = valid_code(request.args.get('code'))
    if not annotator:
        return jsonify(_NO_CODE), 403
    annotations = load_annotations(snapshot_id, annotator)
    if (DATA_DIR / snapshot_id / "page.graph.json").exists():
        hashes = fingerprints(snapshot_id)
        annotations = [a for a in annotations if all(a.get(k) == v for k, v in hashes.items())]
    return jsonify(annotations)


@app.route('/api/walk/<snapshot_id>', methods=['GET'])
def api_get_walk(snapshot_id):
    code = valid_code(request.args.get("code"))
    if not code:
        return jsonify(_NO_CODE), 403
    if not (DATA_DIR / snapshot_id / "page.graph.json").exists():
        return jsonify({"error": "This page has no graph yet."}), 404
    if closed_to(snapshot_id, code):
        return jsonify({"error": PAGE_FULL}), 409
    with database():
        record_page_open(snapshot_id, code)
        record = current_walk(snapshot_id, code)
        sources = walk_sources(snapshot_id)
        counts = current_pair_counts(snapshot_id)[code]
        completed = completed_codes(snapshot_id)
        for source in sources:
            source["state"] = record["states"].get(str(source["node_id"]), "unfinished")
            source["target_count"] = counts[source["node_id"]]
        current = record.get("current_source")
        if current not in {s["node_id"] for s in sources}:
            current = next((s["node_id"] for s in sources if s["state"] == "unfinished"),
                           sources[0]["node_id"] if sources else None)
        locked = first_pass_locked(snapshot_id, code)
        review_available = len(completed) >= ANNOTATORS_PER_PAGE and code in completed[:ANNOTATORS_PER_PAGE]
        done = ((bool(record.get("completed_at")) and walk_is_complete(snapshot_id, code, record))
                if is_practice(snapshot_id) else code in completed)
        events = [e for e in request.args.get("events", "").split(",") if e in practice.EVENTS]
        return jsonify({**fingerprints(snapshot_id), "sources": sources,
                        "current_source": current, "total": len(sources),
                        "practice": is_practice(snapshot_id),
                        "practice_check": practice_result(snapshot_id, code, record, sources, done, events,
                                                          request.args.get("opened") == "1"),
                        "completed": done,
                        "counted": code in completed[:ANNOTATORS_PER_PAGE],
                        "return_notice": optional_review.RETURN_NOTICE if code in completed else None,
                        "review_available": review_available,
                        "review_notice": REVIEW_NOTICE if review_available and not locked else None,
                        "first_pass_locked": locked,
                        "locked_notice": FIRST_PASS_LOCKED if locked else None,
                        "reviewed": sum(s["state"] != "unfinished" for s in sources)})


@app.route('/api/walk/<snapshot_id>', methods=['POST'])
def api_save_walk(snapshot_id):
    data = request.get_json() or {}
    code = valid_code(data.get("code"))
    if not code:
        return jsonify(_NO_CODE), 403
    if not (DATA_DIR / snapshot_id / "page.graph.json").exists():
        return jsonify({"error": "This page has no graph yet."}), 404
    if closed_to(snapshot_id, code):
        return jsonify({"error": PAGE_FULL}), 409
    if first_pass_locked(snapshot_id, code):  # Answers and the saved position alike.
        return jsonify({"error": FIRST_PASS_LOCKED}), 409
    with database() as db:
        if any(data.get(k) != v for k, v in fingerprints(snapshot_id).items()):
            return jsonify({"error": "The saved page changed. Reload before reviewing."}), 409
        if "current_source" in data:
            current = data["current_source"]
            if current not in {s["node_id"] for s in walk_sources(snapshot_id)}:
                return jsonify({"error": "Unknown source."}), 422
            walks = load_walks(snapshot_id)
            record = current_walk(snapshot_id, code)
            record["current_source"] = current
            walks[code] = record
            save_walks(snapshot_id, walks)
            return jsonify({"success": True})
        source_id, state = data.get("source_id"), data.get("state")
        if source_id not in {s["node_id"] for s in walk_sources(snapshot_id)}:
            return jsonify({"error": "Unknown source."}), 422
        if state not in {"targets", "none", "unsure", "unfinished"}:
            return jsonify({"error": "Unknown review state."}), 422
        pairs = source_pairs(snapshot_id, code, source_id)
        if (state == "targets" and not pairs) or (state in {"none", "unsure"} and pairs):
            return jsonify({"error": "Review targets after saving them; remove targets before choosing none or unsure."}), 422
        walks = load_walks(snapshot_id)
        record = current_walk(snapshot_id, code)
        if record["states"].get(str(source_id)) == state:
            # The answer this element already has: nothing changes, so nothing is rewritten. Every answer used to
            # take the page's completion back, so a repeated click could un-complete a finished page and change
            # which three walks count (Codex's answer-buttons audit, 22 Dec 2026). A changed answer still does.
            return jsonify({"success": True})
        record["states"][str(source_id)] = state
        # An answer never moves the walk: keep it on the element just answered.
        record["current_source"] = source_id
        record.pop("completed_at", None)
        db.execute("DELETE FROM completions WHERE snapshot = ? AND code = ?", (snapshot_id, code))
        walks[code] = record
        save_walks(snapshot_id, walks)
    return jsonify({"success": True})


@app.route('/api/walk/<snapshot_id>/complete', methods=['POST'])
def api_complete_walk(snapshot_id):
    data = request.get_json() or {}
    code = valid_code(data.get("code"))
    if not code:
        return jsonify(_NO_CODE), 403
    if not (DATA_DIR / snapshot_id / "page.graph.json").exists():
        return jsonify({"error": "This page has no graph yet."}), 404
    if first_pass_locked(snapshot_id, code):
        return jsonify({"error": FIRST_PASS_LOCKED}), 409
    with database() as db:
        if any(data.get(k) != v for k, v in fingerprints(snapshot_id).items()):
            return jsonify({"error": "The saved page changed. Reload before completing."}), 409
        record = current_walk(snapshot_id, code)
        if not walk_is_complete(snapshot_id, code, record):
            return jsonify({"error": "Review every source before completing this page."}), 422
        events = [e for e in data.get("events") or [] if isinstance(e, str) and e in practice.EVENTS]
        result = practice_result(snapshot_id, code, record, walk_sources(snapshot_id), False, events)
        if result is not None and not result["can_complete"]:
            # Practice 4 teaches completing a page: it completes only once its steps are done (two Unsure
            # answers used to complete it; UI and practice jury, 20 Dec 2026).
            return jsonify({"error": practice.NOT_READY, "practice": True}), 422
        walks = load_walks(snapshot_id)
        record.setdefault("completed_at", datetime.utcnow().isoformat())
        # Historical records without an opening are left without a duration.
        db.execute('UPDATE page_times SET first_completed_at = ? '
                   'WHERE snapshot = ? AND code = ? AND first_completed_at IS NULL',
                   (datetime.now(timezone.utc).isoformat(), snapshot_id, code))
        walks[code] = record
        save_walks(snapshot_id, walks)
        db.execute("INSERT INTO completions(snapshot, code) VALUES (?, ?) "
                   "ON CONFLICT(snapshot, code) DO NOTHING", (snapshot_id, code))
        counted = code in completed_codes(snapshot_id)[:ANNOTATORS_PER_PAGE]
    return jsonify({"success": True, "completed": True, "counted": counted,
                    **({"practice": True} if is_practice(snapshot_id) else {})})


def _match_annotation(a: dict, src: str, tgt: str) -> bool:
    """Check if an annotation record matches a source/target xpath pair."""
    return a.get('source') == src and a.get('target') == tgt


@app.route('/optional-review/<snapshot_id>')
def optional_review_page(snapshot_id):
    if is_practice(snapshot_id) or not (DATA_DIR / snapshot_id / 'page.graph.json').exists():
        abort(404)
    return render_template('optional_review.html', snapshot_id=snapshot_id)


@app.route('/api/optional-review/<snapshot_id>', methods=['GET', 'POST'])
def api_optional_review(snapshot_id):
    data = (request.get_json(silent=True) or {}) if request.method == 'POST' else request.args
    code = valid_code(data.get('code'))
    if not code:
        return jsonify(_NO_CODE), 403
    if is_practice(snapshot_id) or not (DATA_DIR / snapshot_id / 'page.graph.json').exists():
        abort(404)
    counted = completed_codes(snapshot_id)[:ANNOTATORS_PER_PAGE]
    if len(counted) < ANNOTATORS_PER_PAGE:
        return jsonify({'error': 'The optional review opens after the page\'s other annotators finish.'}), 409
    if code not in counted:
        return jsonify({'error': 'This review is available only to this page\'s three counted annotators.'}), 403
    with database() as db:
        hashes = fingerprints(snapshot_id)
        saved = optional_review.saved_draw(db, snapshot_id, code)
        if request.method == 'POST':
            if (not saved or any(data.get(k) != v or saved.get(k) != v for k, v in hashes.items())):
                return jsonify({'error': 'Reload the optional review before answering.'}), 409
            pair_index, answer = data.get('pair_index'), data.get('answer')
            if (type(pair_index) is not int or not 0 <= pair_index < len(saved['pairs'])
                    or not isinstance(answer, str) or answer not in {'yes', 'no', 'unsure'}):
                return jsonify({'error': 'Choose Yes, No or Unsure for a displayed pair.'}), 422
            db.execute('INSERT INTO optional_review_answers VALUES (?, ?, ?, ?) '
                       'ON CONFLICT(snapshot, code, pair_index) DO UPDATE SET answer = excluded.answer',
                       (snapshot_id, code, pair_index, answer))
            return jsonify({'success': True})
        if saved and any(saved.get(k) != v for k, v in hashes.items()):
            # Recaptured pages require new first passes; old review answers cannot
            # be attached to the replacement graph's IDs.
            db.execute('DELETE FROM optional_review_answers WHERE snapshot = ? AND code = ?', (snapshot_id, code))
            db.execute('DELETE FROM optional_review_draws WHERE snapshot = ? AND code = ?', (snapshot_id, code))
            saved = None
        if saved is None:
            graph = json.loads((DATA_DIR / snapshot_id / 'page.graph.json').read_text(encoding='utf-8'))
            saved = {**hashes, 'pairs': optional_review.draw(snapshot_id, code, graph, graph_index(snapshot_id),
                walk_sources(snapshot_id), load_annotations(snapshot_id), counted, hashes, widget_roles())}
            db.execute('INSERT INTO optional_review_draws VALUES (?, ?, ?)', (snapshot_id, code, json.dumps(saved)))
        answers = dict(db.execute('SELECT pair_index, answer FROM optional_review_answers WHERE snapshot = ? AND code = ?',
                                  (snapshot_id, code)))
        nodes = graph_index(snapshot_id).nodes
        return jsonify({**hashes, 'pairs': [{**pair,
            'source_xpath': nodes[pair['source_id']]['xpath'], 'target_xpath': nodes[pair['target_id']]['xpath'],
            'answer': answers.get(i)} for i, pair in enumerate(saved['pairs'])]})


@app.route('/consent')
def consent():
    token = secrets.token_urlsafe(32)
    with database() as db:
        if recruitment_closed(db):
            response = app.make_response(render_template('study_full.html'))
            response.headers['Cache-Control'] = 'no-store'
            return response
        db.execute("DELETE FROM consent_tokens WHERE expires < ?", (time.time(),))
        db.execute("INSERT INTO consent_tokens VALUES (?, ?)",
                   (hashlib.sha256(token.encode()).hexdigest(), time.time() + 3600))
    response = app.make_response(render_template('consent.html', token=token,
        consent_text=(APP_DIR / 'consent.txt').read_text(encoding='utf-8')))
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.route('/api/code', methods=['POST'])
def api_issue_code():
    """Issue a new random study code. Nothing about the person is asked or stored."""
    data = request.get_json(silent=True) if request.is_json else request.form
    data = data or {}
    if data.get('decision') != 'agree' or not isinstance(data.get('token'), str):
        return jsonify({'error': 'Please read the consent page and choose I agree.'}), 403
    with database() as db:
        token = hashlib.sha256(data['token'].encode()).hexdigest()
        result = db.execute('DELETE FROM consent_tokens WHERE token = ? AND expires >= ?',
                            (token, time.time()))
        if result.rowcount != 1:
            return jsonify({'error': 'Please open the consent page again.'}), 403
        try:
            code = issue_code()
        except EnrollmentFull:
            if request.is_json:
                return jsonify({'error': 'The study is full'}), 409
            return render_template('study_full.html'), 409
    if request.is_json:
        return jsonify({'code': code}), 201
    response = app.make_response(render_template('code_issued.html', code=code))
    response.headers['Cache-Control'] = 'no-store'
    return response, 201


@app.route('/withdraw')
def withdraw_page():
    return render_template('withdraw.html')


@app.route('/api/withdraw', methods=['POST'])
def api_withdraw():
    data = request.get_json(silent=True) or {}
    if data.get('confirm') is not True:
        return jsonify({'error': 'Confirm that you want to delete your study records.'}), 422
    code = normalize_code(data.get('code'))
    try:
        # Own the transaction so insert, purge AND commit failures return 503.
        # Never report success before the commit; an uncertain commit is retryable.
        with store.transaction(DATA_DIR) as db:
            withdrawn = withdrawn_codes(db)
            if not code or (code not in withdrawn and db.execute(
                    'SELECT code FROM codes WHERE code = ?', (code,)).fetchone() is None):
                return jsonify(_NO_CODE), 403
            db.execute('INSERT INTO withdrawals(code) VALUES (?) ON CONFLICT(code) DO NOTHING', (code,))
            purge(db, {code})
    except Exception:
        return jsonify({'error': 'Withdrawal could not be saved. Please try again.'}), 503
    return jsonify({'success': True})


@app.route('/api/code/check', methods=['POST'])
def api_check_code():
    code = valid_code((request.get_json() or {}).get("code"))
    return jsonify({"ok": bool(code), "code": code})


@app.route('/api/resolve/<snapshot_id>', methods=['POST'])
def api_resolve(snapshot_id):
    """Resolve one click to a graph node, so the annotator sees exactly what would be saved."""
    data = request.get_json() or {}
    kind = data.get("kind")
    if kind not in ("source", "target"):
        return jsonify({"ok": False, "reason": "kind must be 'source' or 'target'"}), 400
    return jsonify(resolve_click(snapshot_id, data.get("xpath", ""), kind, data.get("text")))


@app.route('/api/annotations/<snapshot_id>', methods=['POST'])
def api_save_annotation(snapshot_id):
    """Save a new annotation. Both ends are re-resolved here; nothing unresolved is ever stored."""
    data = request.get_json()

    if not data or 'source' not in data or 'target' not in data:
        return jsonify({"error": "Missing source or target"}), 400

    raw_source = data['source']
    raw_target = data['target']
    annotator = valid_code(data.get('annotator'))
    if not annotator:
        return jsonify(_NO_CODE), 403
    if closed_to(snapshot_id, annotator):
        return jsonify({"error": PAGE_FULL}), 409
    if first_pass_locked(snapshot_id, annotator):
        return jsonify({"error": FIRST_PASS_LOCKED}), 409

    src = resolve_click(snapshot_id, raw_source, "source", data.get("source_text"))
    tgt = resolve_click(snapshot_id, raw_target, "target", data.get("target_text"))
    refusal = click_resolution.check_pair(src, tgt)
    if refusal:
        return jsonify({"error": refusal}), 422
    # The walk asks only about its own sources (a capped page's shown 50); the walk API
    # refuses an answer for any other source with the same words.
    if str(src["node_id"]) not in shown_source_ids(snapshot_id):
        return jsonify({"error": "Unknown source."}), 422

    # Ensure read-modify-write is atomic for concurrent save requests
    with database():
        annotations = load_annotations(snapshot_id)
        hashes = fingerprints(snapshot_id)

        # De-dup per annotator + resolved node pair (two clicks on the same text are one annotation)
        existing = next((a for a in annotations if
            a.get('annotator') == annotator
            and (a.get('graph_mapping') or {}).get('source_id') == src['node_id']
            and (a.get('graph_mapping') or {}).get('target_id') == tgt['node_id']
            and all(a.get(k) == v for k, v in hashes.items())
        ), None)
        if existing:
            return jsonify({"success": True, "duplicate": True, "annotation": existing,
                            "message": "Annotation already exists"}), 200

        annotation = {
            "source": raw_source,
            "target": raw_target,
            "annotator": annotator,
            "created_at": datetime.utcnow().isoformat(),
            "graph_mapping": {
                "source_xpath": src["xpath"],
                "target_xpath": tgt["xpath"],
                "source_id": src["node_id"],
                "target_id": tgt["node_id"],
                "source_role": src["role"],
                "target_role": tgt["role"],
                "source_name": src["name"],
                "target_name": tgt["name"],
            },
            **hashes,
        }
        annotations.append(annotation)
        save_annotations(snapshot_id, annotations)
        invalidate_review(snapshot_id, annotator, src["node_id"])
        return jsonify({"success": True, "message": "Annotation saved", "annotation": annotation}), 201


@app.route('/api/annotations/<snapshot_id>', methods=['DELETE'])
def api_delete_annotation(snapshot_id):
    """Delete an annotation (only if it belongs to the annotator)."""
    data = request.get_json()
    
    if not data or 'source' not in data or 'target' not in data:
        return jsonify({"error": "Missing source or target"}), 400
    
    annotator = valid_code(data.get('annotator'))
    if not annotator:
        return jsonify(_NO_CODE), 403
    if first_pass_locked(snapshot_id, annotator):
        return jsonify({"error": FIRST_PASS_LOCKED}), 409
    raw_source = data['source']
    raw_target = data['target']

    with database():
        annotations = load_annotations(snapshot_id)  # Load all annotations

        # Filter out the annotation to delete
        original_count = len(annotations)
        annotations = [
            a for a in annotations
            if not (
                _match_annotation(a, raw_source, raw_target)
                and a.get('annotator') == annotator
            )
        ]

        if len(annotations) < original_count:
            removed = [a for a in load_annotations(snapshot_id)
                       if _match_annotation(a, raw_source, raw_target) and a.get('annotator') == annotator]
            save_annotations(snapshot_id, annotations)
            for annotation in removed:
                invalidate_review(snapshot_id, annotator, (annotation.get("graph_mapping") or {}).get("source_id"))
            return jsonify({"success": True, "message": "Annotation deleted"}), 200
        else:
            return jsonify({"success": False, "message": "Annotation not found or not yours"}), 404


@app.route('/api/graph/<snapshot_id>/xpaths', methods=['GET'])
def api_graph_xpaths(snapshot_id):
    """Get graph XPaths for validation."""
    xpaths = load_graph_xpaths(snapshot_id)
    return jsonify(xpaths)


# ---------------------------------------------------------------------
# Coverage API (read-only)
#
# Replaces the removed pre-assignment subsystem (advisor directive, 2026-07-02).
# Annotators are no longer assigned to pages or gated on an assignment; anyone in
# the pool may annotate any open page. The protocol's "3 unique annotators per
# page" is preserved as a COVERAGE TARGET measured from the annotations actually
# on disk, not as an access-control rule. See docs/DEVIATIONS.md.
# ---------------------------------------------------------------------

def _page_coverage(website_dir: Path, target: int) -> dict:
    """Coverage uses completed walks, including all-none walks, never pair counts."""
    n = len(completed_codes(website_dir.name))
    return {
        "page": website_dir.name,
        "n_annotators": min(n, target),
        "n_completions": n,
        "target": target,
        "remaining": max(0, target - n),
        "complete": n >= target,
    }


@app.route('/api/coverage/<snapshot_id>', methods=['GET'])
def api_page_coverage(snapshot_id):
    """How many distinct annotators have annotated this page (vs the target)."""
    if is_practice(snapshot_id):
        return jsonify({"error": "Practice pages do not count toward study coverage."}), 404
    return jsonify(_page_coverage(DATA_DIR / snapshot_id, ANNOTATORS_PER_PAGE))


@app.route('/api/coverage', methods=['GET'])
def api_coverage():
    """Coverage across every page with a snapshot — which pages still need annotators."""
    pages = [
        _page_coverage(d, ANNOTATORS_PER_PAGE)
        for d in sorted(DATA_DIR.iterdir())
        if d.is_dir() and not is_practice(d.name) and (d / "snapshot.html").exists()
    ]
    return jsonify({
        "target_per_page": ANNOTATORS_PER_PAGE,
        "pages": len(pages),
        "complete_pages": sum(1 for p in pages if p["complete"]),
        "slots_filled": sum(min(p["n_annotators"], ANNOTATORS_PER_PAGE) for p in pages),
        "slots_total": len(pages) * ANNOTATORS_PER_PAGE,
        "needs_annotators": [p["page"] for p in pages if not p["complete"]],
        "detail": pages,
    })


@app.route('/static/annotator.js')
def serve_annotator_js():
    """Serve the annotator.js from app directory."""
    return send_from_directory(str(APP_DIR), 'annotator.js')


@app.route('/static/guided_walk.js')
def serve_guided_walk_js():
    return send_from_directory(str(APP_DIR), 'guided_walk.js')


@app.route('/static/optional_review.js')
def serve_optional_review():
    return send_from_directory(str(APP_DIR), 'optional_review.js')


@app.route('/static/snapshot_layout.js')
def serve_snapshot_layout_js():
    return send_from_directory(str(APP_DIR), 'snapshot_layout.js')


@app.route('/static/annotation_overlay.css')
def serve_annotation_overlay_css():
    return send_from_directory(str(APP_DIR), 'annotation_overlay.css')


@app.route('/static/annotation_api.js')
def serve_annotation_api_js():
    return send_from_directory(str(APP_DIR), 'annotation_api.js')


@app.route('/static/ui.css')
def serve_ui_css():
    """The shared buttons, chips and screens of the tool's own pages (UI and practice jury, 20 Dec 2026)."""
    return send_from_directory(str(APP_DIR), 'ui.css')


# ---------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Web-based annotation server")
    parser.add_argument("--port", type=int, default=5000, help="Port to run server on")
    parser.add_argument("--host", default="0.0.0.0", help="Host to bind to")
    parser.add_argument("--debug", action="store_true", help="Run in debug mode")
    args = parser.parse_args()
    
    print(f"🌐 Starting annotation server on http://{args.host}:{args.port}")
    print(f"📁 Data directory: {DATA_DIR.absolute()}")
    print(f"🔧 Available snapshots: {len(get_available_snapshots())}")
    
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
