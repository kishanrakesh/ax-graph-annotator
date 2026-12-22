# AX Graph annotation tool

This web tool lets people mark which parts of a page help explain another element. It serves frozen pages and saves annotations through a Flask API, with five fictional practice pages for local UI development.

Use Python 3.12 and run these commands from the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
unset DATABASE_URL DYNO WITHDRAWAL_DATABASE_URL RECRUITMENT_HOLD RECOVERY_HOLD
python app/web_annotator.py --host 127.0.0.1 --port 5000
```

Open http://127.0.0.1:5000. Get a local demo code through the demo consent screen. Open Practice 1 through Practice 5 in order. The guide explains the controls. SQLite is the default and creates `data/annotations.sqlite3`. This is a development demo, not study enrollment. Use invented answers and keep databases, codes, logs and exports out of commits.

The study pages and the collected data are not in this repository. They will be released with the paper. This public demo needs only the five practice pages, made by Kishan Rakesh. Its consent and guide are local development text.

The tutorial video is omitted because it will be re-rendered. Until `media/tutorial.mp4` is added, the home page says "Video: to be added" and `/tutorial-video` returns 404.

To run the public tests:

```bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
PYTHONPATH=app:tests:scripts python -m pytest -q tests
```

Playwright supplies the Node runtime used by JavaScript checks. Some tests need Chromium. Postgres tests use an isolated pgserver database. Tests requiring unavailable browsers, servers or excluded captures can skip; a skip does not verify that behavior.

UI contributions are welcome by pull request. See CONTRIBUTING.md for screenshots, licensing, acknowledgment and study timing.

Copyright 2026 Kishan Rakesh. Licensed under Apache-2.0; see LICENSE. The grant covers this public code and the author-made practice pages. It does not cover excluded third-party website captures.

Study contact: Kishan.Rakesh@UTDallas.edu.
