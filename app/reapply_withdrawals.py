"""Union validated withdrawal lists and reapply deletions in one transaction.

Recovery inputs are JSON objects with `withdrawals` (codes) and `enrollment_total`.
Production inputs remain inside Heroku; never save live codes to external disk.
The local drill can consume synthetic inputs or authenticated encrypted backups.
"""
import argparse
import json
from pathlib import Path
import re
import annotation_store as store

TABLES = ('codes', 'annotations', 'walks', 'completions', 'page_times',
          'optional_review_draws', 'optional_review_answers')


def purge(db, codes):
    for code in codes:
        ids = [row[0] for row in db.execute('SELECT id, record FROM annotations')
               if json.loads(row[1]).get('annotator') == code]
        db.executemany('DELETE FROM annotations WHERE id = ?', [(i,) for i in ids])
        for table in TABLES:
            if table != 'annotations':
                db.execute(f'DELETE FROM {table} WHERE code = ?', (code,))


def validate_state(state):
    if not isinstance(state, dict) or set(state) != {'withdrawals', 'enrollment_total'}:
        raise ValueError('Recovery state requires withdrawals and enrollment_total only.')
    codes, total = state['withdrawals'], state['enrollment_total']
    if (not isinstance(codes, list) or any(not isinstance(c, str) or not re.fullmatch(r'[A-Z0-9]{4}-[A-Z0-9]{4}', c) for c in codes)
            or type(total) is not int or total < 0):
        raise ValueError('Invalid recovery codes or enrollment total.')
    return set(codes), total


def verify(db):
    codes = store.withdrawn_codes(db)
    for table in TABLES:
        if table == 'annotations':
            found = any(json.loads(r[0]).get('annotator') in codes for r in db.execute('SELECT record FROM annotations'))
        else:
            found = db.execute(f'SELECT 1 FROM {table} JOIN withdrawals USING (code) LIMIT 1').fetchone() is not None
        if found:
            raise RuntimeError(f'Withdrawn rows remain in {table}.')
    if db.execute('SELECT count(*) FROM consent_tokens').fetchone()[0]:
        raise RuntimeError('Consent tokens remain after recovery.')
    return {table: db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in TABLES}


def reconcile(db, states=(), totals=(), exact_total=None):
    # Validate every input before mutating. A local drill uses the highest supplied
    # total; production must supply the separately established exact shutdown total.
    validated = [validate_state(state) for state in states]
    supplied = list(totals)
    if any(type(total) is not int or total < 0 for total in supplied):
        raise ValueError('Invalid enrollment total.')
    row = db.execute('SELECT total FROM enrollment_count WHERE singleton = 1').fetchone()
    if row is None:
        raise RuntimeError('Missing enrollment total; establish it before recovery.')
    supplied += [row[0]] + [total for _, total in validated]
    for codes, _ in validated:
        db.executemany('INSERT INTO withdrawals VALUES (?) ON CONFLICT(code) DO NOTHING', [(c,) for c in codes])
    codes = store.withdrawn_codes(db)
    total = max(supplied)
    if exact_total is not None:
        if type(exact_total) is not int or exact_total < total:
            raise ValueError('Exact total must cover every validated enrollment total.')
        total = exact_total
    if total < len(codes | {r[0] for r in db.execute('SELECT code FROM codes')}):
        raise ValueError('Enrollment total cannot cover known participants.')
    purge(db, codes)
    db.execute('DELETE FROM consent_tokens')
    db.execute('UPDATE enrollment_count SET total = ? WHERE singleton = 1', (total,))
    counts = verify(db)
    return {'withdrawn_count': len(codes), 'enrollment_total': total, 'rows': counts}


def reapply(data_dir, states=(), totals=(), exact_total=None):
    with store.transaction(data_dir) as db:
        result = reconcile(db, states, totals, exact_total)
    return result['withdrawn_count']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data'))
    parser.add_argument('--state', type=Path, action='append', default=[], help='Validated synthetic/local JSON state; repeatable')
    parser.add_argument('--total', type=int, action='append', default=[])
    parser.add_argument('--exact-total', type=int)
    args = parser.parse_args()
    print('Reapplied withdrawals:', reapply(args.data, [json.loads(p.read_text()) for p in args.state], args.total, args.exact_total))
