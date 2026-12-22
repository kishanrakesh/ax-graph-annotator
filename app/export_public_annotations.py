"""Create ONLY the participant-record portion of a public release for joint review.

python app/export_public_annotations.py --data data --output /tmp/public-records.json
The analysis export remains private. No code-to-number mapping is written.
Partial and surplus current walks are retained; unknown durations are null.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import secrets

from flask import g
import annotation_store as store
import web_annotator as wa
import optional_review


def export(data_dir, output):
    store.require_exports_open()
    data_dir, output = Path(data_dir), Path(output)
    if output.exists():
        raise FileExistsError('Public output already exists; choose a new path.')
    if not os.environ.get('DATABASE_URL') and not (data_dir / 'annotations.sqlite3').exists():
        raise ValueError('No live SQLite database to export.')
    previous = wa.DATA_DIR
    wa.DATA_DIR = data_dir
    try:
        with wa.app.app_context(), store.transaction(data_dir) as db:
            g.annotation_db = db
            store.withdrawn_codes(db)
            eligible = set(wa._load_codes()) - wa.withdrawn_codes()
            pages = []
            for page in sorted(data_dir.iterdir()):
                if not page.is_dir() or page.name.startswith('practice_') or not (page / 'page.graph.json').exists():
                    continue
                hashes = wa.fingerprints(page.name)
                source_ids = {str(source['node_id']): source['node_id'] for source in wa.walk_sources(page.name)}
                # Only pairs whose source is in the walk (a capped page's shown 50), like the answers below.
                pairs = [a for a in store.load_annotations(db, page.name)
                         if a.get('annotator') in eligible and all(a.get(k) == v for k, v in hashes.items())
                         and str((a.get('graph_mapping') or {}).get('source_id')) in source_ids]
                walks = {code: record for code, record in store.load_walks(db, page.name).items()
                         if code in eligible and all(record.get(k) == v for k, v in hashes.items())}
                timings = {row[0]: (row[1], row[2]) for row in db.execute(
                    'SELECT code, first_opened_at, first_completed_at FROM page_times WHERE snapshot = ?', (page.name,))}
                for code in set(walks) | {a['annotator'] for a in pairs} | (set(timings) & eligible):
                    opened, finished = timings.get(code, (None, None))
                    duration = None
                    if opened and finished:
                        duration = (datetime.fromisoformat(finished) - datetime.fromisoformat(opened)).total_seconds()
                        if duration < 0:
                            raise ValueError('Completion precedes opening; check source timing.')
                    pages.append((code, {'page': page.name, 'duration_seconds': duration,
                        **({'optional_review': answers} if (answers := optional_review.answered_pairs(db, page.name, code, hashes)) else {}),
                        'annotations': [{'source_id': a['graph_mapping']['source_id'],
                                         'target_id': a['graph_mapping']['target_id']}
                                        for a in pairs if a['annotator'] == code],
                        'answers': [{'source_id': source_ids[source], 'state': state}
                                    for source, state in walks.get(code, {}).get('states', {}).items()
                                    if source in source_ids and state in {'targets', 'none', 'unsure', 'unfinished'}]}))
            codes = sorted({code for code, _ in pages})
            random = secrets.SystemRandom()
            random.shuffle(codes)
            numbers = {code: n for n, code in enumerate(codes, 1)}
            records = [{'participant': numbers[code], **record} for code, record in pages]
            random.shuffle(records)
            payload = json.dumps(records, indent=2, allow_nan=False)
        # Exclusive create after all validation; no mapping, database or capture copied.
        with output.open('x', encoding='utf-8') as target:
            try:
                target.write(payload + '\n')
            except BaseException:
                output.unlink()
                raise
        return records
    finally:
        wa.DATA_DIR = previous


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print('Exported public page records:', len(export(args.data, args.output)))
